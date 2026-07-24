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

SCHEMA_VERSION = "signalforge_all_structure_prior_close_policy_economic_preflight.v1_0_2"
ARTIFACT_TYPE = "signalforge_all_structure_prior_close_policy_economic_preflight"
CACHE_ARTIFACT_TYPE = "signalforge_all_structure_prior_close_policy_economic_preflight_cache"

POLICY_ID = "prior_close_c05_s2000"
MAX_PRIOR_CALENDAR_DAYS = 5
MAX_HOLDING_SHORTFALL_FRACTION = 0.20

EXPECTED_SELECTED_ROWS = 346_604
EXPECTED_SELECTED_CURRENT_CONTROLS = 6_755
EXPECTED_SELECTED_ALTERNATIVES = 339_849
EXPECTED_RESIDUAL_ROWS = 2_346_562
EXPECTED_CURRENT_COMPLETE_ROWS = 2_588_664
EXPECTED_SAME_EXPIRATION_ROWS = 4_935_443
EXPECTED_BASELINE_ROWS = 63_094

EXPECTED_GRID_SUMMARY_SHA256 = "7392d7b586bd2b6d84843b61d801a3fe179166c34019f770d7e36296ca55e56c"
EXPECTED_GRID_SOURCE_SHA256 = "bbb4d0e72c940422b9b1b7afb80b627c22d5f4e20d6271ccb5771efd3230c28e"
EXPECTED_PRIOR_SOURCE_SHA256 = "e404af18d3bfab6e80c4a9c8bf9eb1b90e2b07e7c49ef3551819e4dc6307467c"
EXPECTED_PREFLIGHT_SOURCE_SHA256 = "c7c17e1f9640f979bdf904b0cbc474f21cc2948c2c8f62631351258522d07dea"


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


def policy_eligible(prior_days: int | None, shortfall_fraction: float | None) -> bool:
    return (
        prior_days is not None
        and shortfall_fraction is not None
        and 1 <= int(prior_days) <= MAX_PRIOR_CALENDAR_DAYS
        and 0.0 < float(shortfall_fraction) <= MAX_HOLDING_SHORTFALL_FRACTION + 1e-12
    )


def _latest_ready_grid(repo_root: Path) -> tuple[Path, dict[str, Any]]:
    filename = "signalforge_all_structure_prior_close_policy_decision_grid_audit_summary.json"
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
            and clean(metrics.get("reference_policy_id")) == POLICY_ID
            and int(metrics.get("reference_recoverable_structure_count") or 0)
            == EXPECTED_SELECTED_ROWS
            and int(metrics.get("residual_structure_count") or 0) == EXPECTED_RESIDUAL_ROWS
            and int(metrics.get("policy_count") or 0) == 35
        ):
            return path, value
    raise FileNotFoundError(f"No ready {filename} satisfying the selected policy contract was found.")


def discover_inputs(repo_root: Path) -> dict[str, Any]:
    grid_summary_path, grid_summary = _latest_ready_grid(repo_root)
    grid_hash = sha256(grid_summary_path)
    if grid_hash != EXPECTED_GRID_SUMMARY_SHA256:
        raise ValueError(
            "Ready policy-grid summary changed: "
            f"expected {EXPECTED_GRID_SUMMARY_SHA256}, found {grid_hash}"
        )

    prior_recovery_glob = clean(
        (grid_summary.get("inputs") or {}).get("prior_recovery_parquet_glob")
    )
    if not prior_recovery_glob:
        raise ValueError("Policy-grid summary did not provide prior_recovery_parquet_glob")

    grid_source = (
        repo_root
        / "src"
        / "signalforge"
        / "backtesting"
        / "all_structure_prior_close_policy_decision_grid_audit.py"
    )
    prior_source = (
        repo_root
        / "src"
        / "signalforge"
        / "backtesting"
        / "all_structure_prior_common_date_recovery_audit.py"
    )
    preflight_source = (
        repo_root
        / "src"
        / "signalforge"
        / "backtesting"
        / "all_structure_bulk_outcome_parity_preflight.py"
    )
    expected_sources = {
        grid_source: EXPECTED_GRID_SOURCE_SHA256,
        prior_source: EXPECTED_PRIOR_SOURCE_SHA256,
        preflight_source: EXPECTED_PREFLIGHT_SOURCE_SHA256,
    }
    for path, expected_hash in expected_sources.items():
        if not path.is_file():
            raise FileNotFoundError(f"Required installed source is missing: {path}")
        actual_hash = sha256(path)
        if actual_hash != expected_hash:
            raise ValueError(
                f"Installed source changed: {path}\n"
                f"Expected: {expected_hash}\nActual:   {actual_hash}"
            )

    structure_summary_path, structure_summary = preflight.discover_structure_summary(repo_root)
    continuity_summary_path, continuity_summary = preflight.discover_continuity_summary(repo_root)
    rebuild_summary_path, rebuild_summary = preflight.discover_clean_rebuild_summary(repo_root)

    structure_cache_root = Path(
        clean((structure_summary.get("cache") or {}).get("cache_root"))
    )
    quotes_valid_path = Path(
        clean((continuity_summary.get("paths") or {}).get("quotes_valid"))
    )
    baseline_path = Path(
        clean((rebuild_summary.get("paths") or {}).get("scheduled_rows_path"))
    )
    if not structure_cache_root.is_dir():
        raise FileNotFoundError(f"Structure cache is missing: {structure_cache_root}")
    if not quotes_valid_path.is_file():
        raise FileNotFoundError(f"Quote cache is missing: {quotes_valid_path}")
    if not baseline_path.is_file():
        raise FileNotFoundError(f"Clean control baseline is missing: {baseline_path}")

    return {
        "grid_summary_path": grid_summary_path,
        "grid_summary": grid_summary,
        "prior_recovery_glob": prior_recovery_glob.replace("\\", "/"),
        "grid_source": grid_source,
        "prior_source": prior_source,
        "preflight_source": preflight_source,
        "structure_summary_path": structure_summary_path,
        "structure_cache_root": structure_cache_root,
        "continuity_summary_path": continuity_summary_path,
        "quotes_valid_path": quotes_valid_path,
        "clean_rebuild_summary_path": rebuild_summary_path,
        "baseline_path": baseline_path,
    }


def cache_key(inputs: Mapping[str, Any]) -> str:
    payload = {
        "schema_version": SCHEMA_VERSION,
        "policy_id": POLICY_ID,
        "grid_summary_sha256": sha256(inputs["grid_summary_path"]),
        "prior_source_sha256": sha256(inputs["prior_source"]),
        "preflight_source_sha256": sha256(inputs["preflight_source"]),
        "quotes_valid_sha256": sha256(inputs["quotes_valid_path"]),
        "baseline_sha256": sha256(inputs["baseline_path"]),
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()[:24]


def _query_dicts(connection: Any, sql: str) -> list[dict[str, Any]]:
    cursor = connection.execute(sql)
    columns = [description[0] for description in cursor.description]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]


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
        connection.execute(f"DROP TABLE IF EXISTS {prefix}_{suffix}")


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
        f"PRAGMA temp_directory={preflight.sql_literal(temp_directory.as_posix())}"
    )
    connection.execute(f"PRAGMA memory_limit={preflight.sql_literal(memory_limit)}")
    preflight.create_source_views(
        connection,
        structure_cache=inputs["structure_cache_root"],
        quotes_path=inputs["quotes_valid_path"],
    )
    connection.execute(
        f"CREATE VIEW prior_recovery AS SELECT * FROM read_parquet("
        f"{preflight.sql_literal(inputs['prior_recovery_glob'])}, hive_partitioning=true)"
    )
    return connection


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
    key = cache_key(inputs)
    cache_root = repo_root / "artifacts" / "prior_close_policy_preflight_cache" / key
    cache_root.mkdir(parents=True, exist_ok=True)

    print(f"[cache] key={key} root={cache_root}", flush=True)
    connection = _open_connection(
        inputs=inputs,
        temp_directory=cache_root / "duckdb_tmp",
        threads=threads,
        memory_limit=memory_limit,
    )

    print("[parity] rebuilding original current-control outcomes", flush=True)
    baseline_stats = preflight.load_baseline(connection, inputs["baseline_path"])
    preflight.build_scope_tables(
        connection,
        prefix="control",
        structure_filter_sql="is_current_control",
    )
    connection.execute(
        f"CREATE TEMP TABLE control_mismatches AS {preflight.mismatch_sql('control')}"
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
    mismatch_reason_counts = {clean(reason): int(count) for reason, count in mismatch_rows}
    original_control_mismatch_count = sum(mismatch_reason_counts.values())
    baseline_overlap_count = int(
        connection.execute(
            "SELECT COUNT(*) FROM control_mismatches WHERE structure_id IS NOT NULL"
        ).fetchone()[0]
    )
    _drop_scope(connection, "control")

    print(f"[policy] selecting {POLICY_ID}", flush=True)
    connection.execute(
        f"""
        CREATE TEMP TABLE selected_policy_rows AS
        SELECT structure_id,
               source_strategy_candidate_id,
               symbol,
               decision_date,
               decision_year,
               strategy,
               holding_period_days,
               is_current_control,
               primary_reason,
               target_exit_date AS scheduled_target_exit_date,
               earliest_expiration,
               latest_prior_common_layer_date AS prespecified_prior_close_date,
               latest_prior_common_layer_id,
               latest_prior_common_layer_type,
               prior_calendar_days,
               realized_holding_calendar_days,
               holding_period_shortfall_fraction
          FROM prior_recovery
         WHERE latest_prior_common_layer_date IS NOT NULL
           AND prior_calendar_days BETWEEN 1 AND {MAX_PRIOR_CALENDAR_DAYS}
           AND holding_period_shortfall_fraction>0
           AND holding_period_shortfall_fraction<={MAX_HOLDING_SHORTFALL_FRACTION}
        """
    )
    selected_counts = connection.execute(
        """
        SELECT COUNT(*)::BIGINT,
               COUNT(DISTINCT structure_id)::BIGINT,
               SUM(CASE WHEN is_current_control THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN NOT is_current_control THEN 1 ELSE 0 END)::BIGINT,
               MIN(prior_calendar_days)::INTEGER,
               MAX(prior_calendar_days)::INTEGER,
               MAX(holding_period_shortfall_fraction)::DOUBLE
          FROM selected_policy_rows
        """
    ).fetchone()

    print(
        f"[policy] selected_rows={int(selected_counts[0]):,} "
        f"controls={int(selected_counts[2] or 0):,} "
        f"alternatives={int(selected_counts[3] or 0):,}",
        flush=True,
    )

    connection.execute(
        """
        CREATE TEMP TABLE policy_structures AS
        SELECT s.* REPLACE(
                   CAST(r.realized_holding_calendar_days AS INTEGER)
                       AS holding_period_days
               )
          FROM structures_all s
          JOIN selected_policy_rows r USING (structure_id)
        """
    )
    connection.execute("DROP VIEW structures_all")
    connection.execute(
        "CREATE VIEW structures_all AS SELECT * FROM policy_structures"
    )

    print("[outcomes] materializing selected prior-close outcomes", flush=True)
    preflight.build_scope_tables(
        connection,
        prefix="policy",
        structure_filter_sql="TRUE",
    )
    connection.execute(
        f"""
        CREATE TEMP VIEW policy_outcomes_enriched AS
        SELECT p.* REPLACE(
                   {preflight.sql_literal(POLICY_ID)} AS lifecycle_policy_id,
                   r.holding_period_days AS holding_period_days
               ),
               r.scheduled_target_exit_date,
               r.prespecified_prior_close_date,
               r.latest_prior_common_layer_id,
               r.latest_prior_common_layer_type,
               r.prior_calendar_days,
               r.realized_holding_calendar_days,
               r.holding_period_shortfall_fraction,
               r.primary_reason
          FROM policy_planning_outcomes p
          JOIN selected_policy_rows r USING (structure_id)
        """
    )

    outcome_path = cache_root / "signalforge_selected_prior_close_policy_outcomes.parquet"
    temporary_outcome_path = outcome_path.with_name(outcome_path.name + ".tmp")
    if temporary_outcome_path.exists():
        temporary_outcome_path.unlink()
    connection.execute(
        f"""
        COPY (
            SELECT * FROM policy_outcomes_enriched ORDER BY structure_id
        ) TO {preflight.sql_literal(temporary_outcome_path.as_posix())}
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
    state_counts = {clean(state): int(count) for state, count in state_rows}
    complete_count = int(state_counts.get("complete", 0))

    metrics_row = connection.execute(
        f"""
        SELECT COUNT(*)::BIGINT,
               COUNT(DISTINCT structure_id)::BIGINT,
               SUM(CASE WHEN data_state='complete' THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN data_state='complete'
                         AND selected_exit_date<>prespecified_prior_close_date
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN data_state='complete' AND (
                         selected_exit_date IS NULL
                         OR entry_net_executable_debit IS NULL
                         OR exit_strategy_executable_value IS NULL
                         OR round_trip_fees_per_contract_dollars IS NULL
                         OR net_pnl_per_contract_dollars IS NULL
                         OR executable_risk_capital_per_contract_dollars IS NULL
                         OR executable_risk_capital_per_contract_dollars<=0
                         OR net_executable_adjusted_return IS NULL
                         OR NOT isfinite(net_pnl_per_contract_dollars)
                         OR NOT isfinite(executable_risk_capital_per_contract_dollars)
                         OR NOT isfinite(net_executable_adjusted_return)
                       ) THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN selected_exit_date>scheduled_target_exit_date
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN prespecified_prior_close_date<=decision_date
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN prior_calendar_days>{MAX_PRIOR_CALENDAR_DAYS}
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN holding_period_shortfall_fraction>
                                  {MAX_HOLDING_SHORTFALL_FRACTION}+1e-12
                        THEN 1 ELSE 0 END)::BIGINT
          FROM policy_outcomes_enriched
        """
    ).fetchone()

    state_report = [
        {
            "data_state": state,
            "structure_count": count,
            "fraction": count / EXPECTED_SELECTED_ROWS,
        }
        for state, count in state_counts.items()
    ]
    strategy_report = _query_dicts(
        connection,
        """
        SELECT strategy,holding_period_days,
               COUNT(*)::BIGINT AS selected_structure_count,
               SUM(CASE WHEN data_state='complete' THEN 1 ELSE 0 END)::BIGINT
                   AS complete_outcome_count,
               SUM(CASE WHEN data_state='complete'
                              AND net_pnl_per_contract_dollars>0
                        THEN 1 ELSE 0 END)*1.0/
                   NULLIF(SUM(CASE WHEN data_state='complete' THEN 1 ELSE 0 END),0)
                   AS positive_outcome_fraction,
               AVG(CASE WHEN data_state='complete'
                        THEN net_executable_adjusted_return END)
                   AS average_adjusted_return,
               MEDIAN(CASE WHEN data_state='complete'
                           THEN net_executable_adjusted_return END)
                   AS median_adjusted_return,
               quantile_cont(
                   CASE WHEN data_state='complete'
                        THEN net_executable_adjusted_return END,0.05
               ) AS p05_adjusted_return,
               quantile_cont(
                   CASE WHEN data_state='complete'
                        THEN net_executable_adjusted_return END,0.95
               ) AS p95_adjusted_return,
               MEDIAN(prior_calendar_days) AS median_prior_calendar_days,
               MEDIAN(holding_period_shortfall_fraction)
                   AS median_holding_shortfall_fraction
          FROM policy_outcomes_enriched
         GROUP BY 1,2
         ORDER BY selected_structure_count DESC,1,2
        """,
    )
    year_report = _query_dicts(
        connection,
        """
        SELECT decision_year,
               COUNT(*)::BIGINT AS selected_structure_count,
               SUM(CASE WHEN data_state='complete' THEN 1 ELSE 0 END)::BIGINT
                   AS complete_outcome_count,
               SUM(CASE WHEN data_state='complete'
                              AND net_pnl_per_contract_dollars>0
                        THEN 1 ELSE 0 END)*1.0/
                   NULLIF(SUM(CASE WHEN data_state='complete' THEN 1 ELSE 0 END),0)
                   AS positive_outcome_fraction,
               AVG(CASE WHEN data_state='complete'
                        THEN net_executable_adjusted_return END)
                   AS average_adjusted_return,
               MEDIAN(CASE WHEN data_state='complete'
                           THEN net_executable_adjusted_return END)
                   AS median_adjusted_return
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
               SUM(CASE WHEN data_state='complete' THEN 1 ELSE 0 END)::BIGINT
                   AS complete_outcome_count,
               SUM(CASE WHEN data_state='complete'
                              AND net_pnl_per_contract_dollars>0
                        THEN 1 ELSE 0 END)*1.0/
                   NULLIF(SUM(CASE WHEN data_state='complete' THEN 1 ELSE 0 END),0)
                   AS positive_outcome_fraction,
               AVG(CASE WHEN data_state='complete'
                        THEN net_executable_adjusted_return END)
                   AS average_adjusted_return,
               MEDIAN(CASE WHEN data_state='complete'
                           THEN net_executable_adjusted_return END)
                   AS median_adjusted_return
          FROM policy_outcomes_enriched
         GROUP BY 1
         ORDER BY 1
        """,
    )
    reason_report = _query_dicts(
        connection,
        """
        SELECT primary_reason,
               COUNT(*)::BIGINT AS selected_structure_count,
               SUM(CASE WHEN data_state='complete' THEN 1 ELSE 0 END)::BIGINT
                   AS complete_outcome_count,
               AVG(CASE WHEN data_state='complete'
                        THEN net_executable_adjusted_return END)
                   AS average_adjusted_return,
               MEDIAN(CASE WHEN data_state='complete'
                           THEN net_executable_adjusted_return END)
                   AS median_adjusted_return
          FROM policy_outcomes_enriched
         GROUP BY 1
         ORDER BY selected_structure_count DESC,1
        """,
    )

    paths = {
        "state_counts": output_dir / "signalforge_prior_close_policy_preflight_state_counts.csv",
        "strategy_horizon": output_dir / "signalforge_prior_close_policy_preflight_by_strategy_horizon.csv",
        "year": output_dir / "signalforge_prior_close_policy_preflight_by_year.csv",
        "candidate_type": output_dir / "signalforge_prior_close_policy_preflight_by_candidate_type.csv",
        "residual_reason": output_dir / "signalforge_prior_close_policy_preflight_by_residual_reason.csv",
    }
    write_csv(paths["state_counts"], state_report)
    write_csv(paths["strategy_horizon"], strategy_report)
    write_csv(paths["year"], year_report)
    write_csv(paths["candidate_type"], candidate_report)
    write_csv(paths["residual_reason"], reason_report)

    recovered_total = int(metrics_row[0])
    unique_ids = int(metrics_row[1])
    selected_date_mismatch_count = int(metrics_row[3] or 0)
    invalid_complete_economics_count = int(metrics_row[4] or 0)
    after_scheduled_target_count = int(metrics_row[5] or 0)
    at_or_before_decision_count = int(metrics_row[6] or 0)
    prior_cap_violation_count = int(metrics_row[7] or 0)
    shortfall_cap_violation_count = int(metrics_row[8] or 0)

    unrecovered_selected_count = EXPECTED_SELECTED_ROWS - complete_count
    projected_complete_count = EXPECTED_CURRENT_COMPLETE_ROWS + complete_count
    projected_completion_fraction = projected_complete_count / EXPECTED_SAME_EXPIRATION_ROWS

    checks = {
        "selected_row_count_exact": recovered_total == EXPECTED_SELECTED_ROWS,
        "selected_ids_unique": unique_ids == EXPECTED_SELECTED_ROWS,
        "selected_current_controls_exact": int(selected_counts[2] or 0)
        == EXPECTED_SELECTED_CURRENT_CONTROLS,
        "selected_alternatives_exact": int(selected_counts[3] or 0)
        == EXPECTED_SELECTED_ALTERNATIVES,
        "minimum_prior_days_exact": int(selected_counts[4] or 0) >= 1,
        "maximum_prior_days_within_cap": int(selected_counts[5] or 999)
        <= MAX_PRIOR_CALENDAR_DAYS,
        "maximum_shortfall_within_cap": float(selected_counts[6] or 999)
        <= MAX_HOLDING_SHORTFALL_FRACTION + 1e-12,
        "original_control_baseline_rows_exact": int(
            baseline_stats.get("row_count") or 0
        )
        == EXPECTED_BASELINE_ROWS,
        "original_control_parity_exact": original_control_mismatch_count == 0,
        "original_control_baseline_overlap_exact": baseline_overlap_count
        == EXPECTED_BASELINE_ROWS,
        "selected_exit_date_exact": selected_date_mismatch_count == 0,
        "complete_economics_valid": invalid_complete_economics_count == 0,
        "no_exit_after_scheduled_target": after_scheduled_target_count == 0,
        "no_exit_at_or_before_decision": at_or_before_decision_count == 0,
        "no_prior_cap_violations": prior_cap_violation_count == 0,
        "no_shortfall_cap_violations": shortfall_cap_violation_count == 0,
        "no_missing_common_date_after_policy": int(
            state_counts.get("partial_missing_target_through_forward_common_date", 0)
        )
        == 0,
        "canonical_mutation_not_performed": True,
        "expectancy_not_trained": True,
        "promotion_not_performed": True,
    }
    blockers = [key for key, value in checks.items() if not value]

    warnings = []
    if complete_count < EXPECTED_SELECTED_ROWS:
        warnings.append(
            f"{unrecovered_selected_count} selected rows remain non-complete because "
            "of non-date outcome states such as risk-capital or execution-price checks."
        )
    control_recovery_fraction = EXPECTED_SELECTED_CURRENT_CONTROLS / 22_217
    alternative_recovery_fraction = EXPECTED_SELECTED_ALTERNATIVES / 2_324_345
    if control_recovery_fraction > alternative_recovery_fraction * 1.5:
        warnings.append(
            "Prior-close recovery is materially more frequent for current controls "
            "than expanded alternatives; label-availability bias remains and must be "
            "represented in expectancy confidence."
        )

    summary_path = (
        output_dir
        / "signalforge_all_structure_prior_close_policy_economic_preflight_summary.json"
    )
    summary = {
        "adapter_type": "all_structure_prior_close_policy_economic_preflight_builder",
        "artifact_type": ARTIFACT_TYPE,
        "schema_version": SCHEMA_VERSION,
        "contract": "all_structure_prior_close_policy_economic_preflight",
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "warning_count": len(warnings),
        "warnings": warnings,
        "checks": checks,
        "inputs": {
            "grid_summary_path": str(inputs["grid_summary_path"]),
            "grid_summary_sha256": sha256(inputs["grid_summary_path"]),
            "prior_recovery_parquet_glob": inputs["prior_recovery_glob"],
            "structure_summary_path": str(inputs["structure_summary_path"]),
            "structure_cache_root": str(inputs["structure_cache_root"]),
            "continuity_summary_path": str(inputs["continuity_summary_path"]),
            "quotes_valid_path": str(inputs["quotes_valid_path"]),
            "quotes_valid_sha256": sha256(inputs["quotes_valid_path"]),
            "clean_rebuild_summary_path": str(inputs["clean_rebuild_summary_path"]),
            "baseline_path": str(inputs["baseline_path"]),
            "baseline_sha256": sha256(inputs["baseline_path"]),
            "grid_source_sha256": sha256(inputs["grid_source"]),
            "prior_source_sha256": sha256(inputs["prior_source"]),
            "preflight_source_sha256": sha256(inputs["preflight_source"]),
        },
        "policy_contract": {
            "policy_id": POLICY_ID,
            "maximum_prior_calendar_days": MAX_PRIOR_CALENDAR_DAYS,
            "maximum_holding_period_shortfall_fraction": MAX_HOLDING_SHORTFALL_FRACTION,
            "decision_date_excluded": True,
            "scheduled_target_date_excluded": True,
            "one_common_date_for_all_legs": True,
            "same_source_layer_required": True,
            "future_profitability_used_to_select_policy": False,
            "policy_selected_for_preflight": True,
            "policy_promoted": False,
        },
        "metrics": {
            "selected_structure_count": recovered_total,
            "selected_unique_structure_id_count": unique_ids,
            "selected_current_control_count": int(selected_counts[2] or 0),
            "selected_alternative_count": int(selected_counts[3] or 0),
            "complete_outcome_count": complete_count,
            "non_complete_selected_count": unrecovered_selected_count,
            "state_counts": state_counts,
            "selected_exit_date_mismatch_count": selected_date_mismatch_count,
            "invalid_complete_economics_count": invalid_complete_economics_count,
            "original_control_mismatch_count": original_control_mismatch_count,
            "original_control_mismatch_reason_counts": mismatch_reason_counts,
            "baseline_overlap_count": baseline_overlap_count,
            "projected_complete_same_expiration_count": projected_complete_count,
            "projected_same_expiration_completion_fraction": projected_completion_fraction,
            "control_recovery_fraction": control_recovery_fraction,
            "alternative_recovery_fraction": alternative_recovery_fraction,
        },
        "cache": {
            "cache_key": key,
            "cache_root": str(cache_root),
            "selected_policy_outcomes_path": str(outcome_path),
            "selected_policy_outcomes_sha256": sha256(outcome_path),
            "selected_policy_outcomes_bytes": outcome_path.stat().st_size,
        },
        "paths": {
            **{key: str(value) for key, value in paths.items()},
            "summary": str(summary_path),
        },
        "assessment": {
            "rematerialization_authorized": not blockers,
            "expectancy_training_authorized": False,
            "interpretation": (
                "The selected prior-close policy was fixed from lifecycle distortion "
                "and coverage evidence before economic outcomes were calculated. "
                "Economic results are validation evidence, not a tuning objective."
            ),
        },
        "recommended_next_action": (
            "when ready, merge these validated selected-policy outcomes into a new "
            "shadow all-structure materialization while preserving all existing complete "
            "control outcomes exactly; keep remaining residuals explicitly censored."
            if not blockers
            else "resolve preflight blockers before any policy rematerialization."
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
    _drop_scope(connection, "policy")
    connection.close()

    print("", flush=True)
    print("--- prior-close policy economic preflight compact ---", flush=True)
    print(f"is_ready: {summary['is_ready']}", flush=True)
    print(f"blocker_count: {summary['blocker_count']}", flush=True)
    print(f"warning_count: {summary['warning_count']}", flush=True)
    print(f"policy_id: {POLICY_ID}", flush=True)
    print(f"selected_structure_count: {recovered_total:,}", flush=True)
    print(f"complete_outcome_count: {complete_count:,}", flush=True)
    print(f"non_complete_selected_count: {unrecovered_selected_count:,}", flush=True)
    print(f"original_control_mismatch_count: {original_control_mismatch_count:,}", flush=True)
    print(
        f"projected_same_expiration_completion_fraction: "
        f"{projected_completion_fraction:.6f}",
        flush=True,
    )
    print(
        f"rematerialization_authorized: {summary['assessment']['rematerialization_authorized']}",
        flush=True,
    )
    print("expectancy_training_authorized: False", flush=True)
    print(f"recommended_next_action: {summary['recommended_next_action']}", flush=True)
    return summary
