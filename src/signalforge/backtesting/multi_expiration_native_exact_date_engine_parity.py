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
    all_structure_bulk_outcome_parity_preflight as parity,
)
from signalforge.backtesting import (
    multi_expiration_coordinated_close_policy_economic_preflight as preflight,
)
from signalforge.backtesting import (
    multi_expiration_exact_date_cross_layer_economic_preflight as shadow,
)
from signalforge.engines.outcomes import (
    multi_expiration_exact_date_coordinated_close as core_engine,
)

SCHEMA_VERSION = (
    "signalforge_multi_expiration_native_exact_date_engine_parity.v1_0_2"
)
ARTIFACT_TYPE = (
    "signalforge_multi_expiration_native_exact_date_engine_parity"
)

EXPECTED_PARITY_SOURCE_SHA256 = (
    "c7c17e1f9640f979bdf904b0cbc474f21cc2948c2c8f62631351258522d07dea"
)
EXPECTED_PREFLIGHT_SOURCE_SHA256 = (
    "bd488a39b27e200b5984a198df76f0710c4b24ae4b2d38e903ac6923442e4911"
)
EXPECTED_SHADOW_SOURCE_SHA256 = (
    "fe4897bcc73b119c04bde2adb730a793af52b792cf94f4c406f62c61d05ceee4"
)
EXPECTED_SHADOW_SUMMARY_SHA256 = (
    "7455a8eae391db5c81fb621517cf9eec9a0db518c67b2535bc7bce1ba8fc5c17"
)

EXPECTED_SELECTED_ROWS = 739_283
EXPECTED_COMPLETE_ROWS = 738_523
EXPECTED_NON_COMPLETE_ROWS = 760
EXPECTED_CROSS_LAYER_ROWS = 106_003
EXPECTED_CROSS_LAYER_LEG_ROWS = 212_006
EXPECTED_BASELINE_ROWS = 63_094

STRING_COLUMNS = [
    "source_strategy_candidate_id",
    "symbol",
    "decision_date",
    "decision_year",
    "strategy",
    "holding_period_days",
    "lifecycle_policy_id",
    "is_current_control",
    "target_exit_date",
    "earliest_expiration",
    "expiration_count",
    "selected_leg_count",
    "selected_exit_date",
    "selected_source_layer_id",
    "data_state",
    "prespecified_coordinated_close_date",
    "original_earliest_expiration",
    "original_latest_expiration",
    "exact_date_layer_state",
    "prior_residual_class",
    "exact_date_provenance_mode",
    "reference_original_layer_pair",
    "reference_original_layer_type_pair",
    "source_lifecycle_policy_id",
    "cross_layer_provenance_policy_id",
    "synthetic_cross_layer_id",
]
NUMERIC_COLUMNS = [
    "entry_net_executable_debit",
    "exit_strategy_executable_value",
    "round_trip_fees_per_contract_dollars",
    "net_pnl_per_contract_dollars",
    "executable_risk_capital_per_contract_dollars",
    "net_executable_adjusted_return",
    "maximum_relative_spread",
]
LINEAGE_STRING_COLUMNS = [
    "option_symbol_norm",
    "quote_date",
    "original_layer_id",
    "original_layer_type",
    "original_source_path",
    "synthetic_layer_id",
    "synthetic_layer_type",
    "provenance_policy_id",
]
LINEAGE_NUMERIC_COLUMNS = ["exit_bid", "exit_ask", "exit_mid"]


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


def sql_literal(value: str | Path) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def quote_identifier(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def _query_dicts(connection: Any, sql: str) -> list[dict[str, Any]]:
    cursor = connection.execute(sql)
    columns = [description[0] for description in cursor.description]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]


def _latest_ready_shadow_summary(
    repo_root: Path,
) -> tuple[Path, dict[str, Any]]:
    filename = (
        "signalforge_multi_expiration_exact_date_cross_layer_"
        "economic_preflight_summary.json"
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
            and int(metrics.get("selected_structure_count") or 0)
            == EXPECTED_SELECTED_ROWS
            and int(metrics.get("complete_outcome_count") or 0)
            == EXPECTED_COMPLETE_ROWS
            and int(metrics.get("non_complete_outcome_count") or 0)
            == EXPECTED_NON_COMPLETE_ROWS
            and int(metrics.get("selected_date_mismatch_count") or 0) == 0
            and int(metrics.get("missing_common_date_count") or 0) == 0
            and int(metrics.get("at_or_after_first_expiration_count") or 0)
            == 0
            and int(metrics.get("invalid_complete_economics_count") or 0)
            == 0
            and bool(
                assessment.get(
                    "native_exact_date_cross_layer_engine_implementation_authorized"
                )
            )
        ):
            return path, value
    raise FileNotFoundError(
        f"No ready {filename} satisfied the native-parity contract."
    )


def discover_inputs(repo_root: Path) -> dict[str, Any]:
    expected_sources = {
        Path(inspect.getsourcefile(parity) or ""):
            EXPECTED_PARITY_SOURCE_SHA256,
        Path(inspect.getsourcefile(preflight) or ""):
            EXPECTED_PREFLIGHT_SOURCE_SHA256,
        Path(inspect.getsourcefile(shadow) or ""):
            EXPECTED_SHADOW_SOURCE_SHA256,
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

    shadow_summary_path, shadow_summary = _latest_ready_shadow_summary(
        repo_root
    )
    actual_summary_hash = sha256(shadow_summary_path)
    if actual_summary_hash != EXPECTED_SHADOW_SUMMARY_SHA256:
        raise ValueError(
            "Shadow economic summary changed: "
            f"expected {EXPECTED_SHADOW_SUMMARY_SHA256}, "
            f"found {actual_summary_hash}"
        )

    shadow_cache = shadow_summary.get("cache") or {}
    shadow_outcome_path = Path(clean(
        shadow_cache.get("exact_date_outcome_path")
    ))
    shadow_lineage_path = Path(clean(
        shadow_cache.get("cross_layer_lineage_path")
    ))
    for path, expected_hash in (
        (
            shadow_outcome_path,
            clean(shadow_cache.get("exact_date_outcome_sha256")),
        ),
        (
            shadow_lineage_path,
            clean(shadow_cache.get("cross_layer_lineage_sha256")),
        ),
    ):
        if not path.is_file():
            raise FileNotFoundError(f"Pinned shadow cache is missing: {path}")
        actual_hash = sha256(path)
        if actual_hash != expected_hash:
            raise ValueError(
                f"Pinned shadow cache changed: {path}\n"
                f"Expected: {expected_hash}\nActual:   {actual_hash}"
            )

    base_inputs = shadow.discover_inputs(repo_root)
    return {
        **base_inputs,
        "shadow_summary_path": shadow_summary_path,
        "shadow_summary": shadow_summary,
        "shadow_outcome_path": shadow_outcome_path,
        "shadow_lineage_path": shadow_lineage_path,
    }


def build_cache_key(inputs: Mapping[str, Any]) -> str:
    payload = {
        "schema_version": SCHEMA_VERSION,
        "core_engine_source_sha256":
            sha256(Path(inspect.getsourcefile(core_engine) or "")),
        "parity_source_sha256":
            sha256(Path(inspect.getsourcefile(parity) or "")),
        "shadow_summary_sha256":
            sha256(inputs["shadow_summary_path"]),
        "shadow_outcome_sha256":
            sha256(inputs["shadow_outcome_path"]),
        "shadow_lineage_sha256":
            sha256(inputs["shadow_lineage_path"]),
        "quotes_sha256": sha256(inputs["quotes_path"]),
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode(
            "utf-8"
        )
    ).hexdigest()[:24]


def _run_control_parity(
    connection: Any,
    baseline_path: Path,
) -> dict[str, Any]:
    baseline_stats = parity.load_baseline(connection, baseline_path)
    parity.build_scope_tables(
        connection,
        prefix="control",
        structure_filter_sql="is_current_control",
    )
    connection.execute(
        "CREATE TEMP TABLE control_mismatches AS "
        + parity.mismatch_sql("control")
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
    mismatch_counts = {
        clean(reason): int(count)
        for reason, count in mismatch_rows
    }
    overlap_count = int(
        connection.execute(
            """
            SELECT COUNT(*)
              FROM control_mismatches
             WHERE structure_id IS NOT NULL
            """
        ).fetchone()[0]
    )
    preflight._drop_scope(connection, "control")
    connection.execute("DROP TABLE IF EXISTS control_mismatches")
    return {
        "baseline_stats": baseline_stats,
        "overlap_count": overlap_count,
        "mismatch_counts": mismatch_counts,
        "mismatch_count": sum(mismatch_counts.values()),
    }


def _comparison_reason_sql(
    *,
    native_alias: str,
    shadow_alias: str,
) -> str:
    clauses = [
        f"WHEN {native_alias}.structure_id IS NULL "
        "THEN 'missing_native_row'",
        f"WHEN {shadow_alias}.structure_id IS NULL "
        "THEN 'missing_shadow_row'",
    ]
    for column in STRING_COLUMNS:
        quoted = quote_identifier(column)
        clauses.append(
            f"WHEN CAST({native_alias}.{quoted} AS VARCHAR) "
            f"IS DISTINCT FROM CAST({shadow_alias}.{quoted} AS VARCHAR) "
            f"THEN '{column}_mismatch'"
        )
    for column in NUMERIC_COLUMNS:
        quoted = quote_identifier(column)
        clauses.append(
            "WHEN "
            f"(({native_alias}.{quoted} IS NULL) <> "
            f"({shadow_alias}.{quoted} IS NULL)) "
            "OR ("
            f"{native_alias}.{quoted} IS NOT NULL "
            f"AND {shadow_alias}.{quoted} IS NOT NULL "
            f"AND ABS({native_alias}.{quoted}-"
            f"{shadow_alias}.{quoted})>1e-9"
            f") THEN '{column}_mismatch'"
        )
    return "CASE\n" + "\n".join(clauses) + "\nELSE NULL END"


def _lineage_reason_sql(
    *,
    native_alias: str,
    shadow_alias: str,
) -> str:
    clauses = [
        f"WHEN {native_alias}.structure_id IS NULL "
        "THEN 'missing_native_lineage'",
        f"WHEN {shadow_alias}.structure_id IS NULL "
        "THEN 'missing_shadow_lineage'",
    ]
    for column in LINEAGE_STRING_COLUMNS:
        quoted = quote_identifier(column)
        clauses.append(
            f"WHEN CAST({native_alias}.{quoted} AS VARCHAR) "
            f"IS DISTINCT FROM CAST({shadow_alias}.{quoted} AS VARCHAR) "
            f"THEN '{column}_mismatch'"
        )
    for column in LINEAGE_NUMERIC_COLUMNS:
        quoted = quote_identifier(column)
        clauses.append(
            "WHEN "
            f"(({native_alias}.{quoted} IS NULL) <> "
            f"({shadow_alias}.{quoted} IS NULL)) "
            "OR ("
            f"{native_alias}.{quoted} IS NOT NULL "
            f"AND {shadow_alias}.{quoted} IS NOT NULL "
            f"AND ABS({native_alias}.{quoted}-"
            f"{shadow_alias}.{quoted})>1e-9"
            f") THEN '{column}_mismatch'"
        )
    return "CASE\n" + "\n".join(clauses) + "\nELSE NULL END"


def _write_parquet(
    connection: Any,
    sql: str,
    destination: Path,
) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(destination.name + ".tmp")
    if temporary.exists():
        temporary.unlink()
    connection.execute(
        f"""
        COPY ({sql})
        TO {sql_literal(temporary.as_posix())}
        (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 100000)
        """
    )
    os.replace(temporary, destination)


def run_parity(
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
        / "multi_expiration_native_exact_date_engine_parity_cache"
        / cache_key
    )
    cache_root.mkdir(parents=True, exist_ok=True)

    connection = preflight._open_connection(
        inputs=inputs,
        temp_directory=cache_root / "duckdb_tmp",
        threads=threads,
        memory_limit=memory_limit,
    )

    print("[control] validating unchanged current-control baseline", flush=True)
    control_parity = _run_control_parity(
        connection,
        inputs["baseline_path"],
    )

    print("[native] running core exact-date coordinated-close engine", flush=True)
    native_contract = core_engine.build_native_scope(
        connection,
        build_scope_tables=parity.build_scope_tables,
        drop_scope=preflight._drop_scope,
        coordinated_policy_id=preflight.POLICY_ID,
        economic_policy_id=parity.POLICY_ID,
        reference_policy_id=shadow.REFERENCE_PROVENANCE_POLICY_ID,
        synthetic_layer_id=shadow.SYNTHETIC_LAYER_ID,
        synthetic_layer_type=shadow.SYNTHETIC_LAYER_TYPE,
        synthetic_source_path=shadow.SYNTHETIC_SOURCE_PATH,
    )

    connection.execute(
        f"""
        CREATE TEMP VIEW shadow_outcomes AS
        SELECT *
          FROM read_parquet(
               {sql_literal(inputs["shadow_outcome_path"].as_posix())}
          )
        """
    )
    connection.execute(
        f"""
        CREATE TEMP VIEW shadow_lineage AS
        SELECT *
          FROM read_parquet(
               {sql_literal(inputs["shadow_lineage_path"].as_posix())}
          )
        """
    )

    native_columns = core_engine.relation_columns(
        connection,
        "core_native_outcomes_enriched",
    )
    shadow_columns = core_engine.relation_columns(
        connection,
        "shadow_outcomes",
    )
    required_columns = {
        "structure_id",
        *STRING_COLUMNS,
        *NUMERIC_COLUMNS,
    }
    missing_native = sorted(required_columns - native_columns)
    missing_shadow = sorted(required_columns - shadow_columns)
    if missing_native or missing_shadow:
        raise ValueError(
            "Native-versus-shadow outcome schema is incomplete: "
            f"missing_native={missing_native}, "
            f"missing_shadow={missing_shadow}"
        )

    reason_sql = _comparison_reason_sql(
        native_alias="n",
        shadow_alias="s",
    )
    connection.execute(
        f"""
        CREATE TEMP TABLE native_shadow_mismatches AS
        SELECT COALESCE(n.structure_id,s.structure_id) AS structure_id,
               {reason_sql} AS mismatch_reason
          FROM core_native_outcomes_enriched n
          FULL OUTER JOIN shadow_outcomes s USING (structure_id)
        """
    )

    lineage_reason_sql = _lineage_reason_sql(
        native_alias="n",
        shadow_alias="s",
    )
    connection.execute(
        f"""
        CREATE TEMP TABLE native_shadow_lineage_mismatches AS
        SELECT COALESCE(n.structure_id,s.structure_id) AS structure_id,
               COALESCE(n.leg_index,s.leg_index) AS leg_index,
               {lineage_reason_sql} AS mismatch_reason
          FROM core_native_lineage n
          FULL OUTER JOIN shadow_lineage s
            USING (structure_id,leg_index)
        """
    )

    outcome_counts = connection.execute(
        """
        SELECT
          (SELECT COUNT(*) FROM core_native_outcomes_enriched)::BIGINT,
          (SELECT COUNT(DISTINCT structure_id)
             FROM core_native_outcomes_enriched)::BIGINT,
          (SELECT COUNT(*)
             FROM core_native_outcomes_enriched
            WHERE data_state='complete')::BIGINT,
          (SELECT COUNT(*)
             FROM native_shadow_mismatches
            WHERE mismatch_reason IS NOT NULL)::BIGINT,
          (SELECT COUNT(*) FROM core_native_lineage)::BIGINT,
          (SELECT COUNT(*)
             FROM native_shadow_lineage_mismatches
            WHERE mismatch_reason IS NOT NULL)::BIGINT,
          (SELECT COUNT(*)
             FROM core_native_outcomes_enriched
            WHERE selected_exit_date<>
                  prespecified_coordinated_close_date)::BIGINT,
          (SELECT COUNT(*)
             FROM core_native_outcomes_enriched
            WHERE selected_exit_date>=
                  original_earliest_expiration)::BIGINT,
          (SELECT COUNT(*)
             FROM core_native_outcomes_enriched
            WHERE data_state=
                  'partial_missing_target_through_forward_common_date')::BIGINT,
          (SELECT COUNT(*)
             FROM core_native_outcomes_enriched
            WHERE data_state=
                  'multi_expiration_contract_only')::BIGINT
        """
    ).fetchone()

    mismatch_rows = _query_dicts(
        connection,
        """
        SELECT mismatch_reason,COUNT(*)::BIGINT AS row_count
          FROM native_shadow_mismatches
         WHERE mismatch_reason IS NOT NULL
         GROUP BY 1
         ORDER BY row_count DESC,1
        """,
    )
    lineage_mismatch_rows = _query_dicts(
        connection,
        """
        SELECT mismatch_reason,COUNT(*)::BIGINT AS row_count
          FROM native_shadow_lineage_mismatches
         WHERE mismatch_reason IS NOT NULL
         GROUP BY 1
         ORDER BY row_count DESC,1
        """,
    )
    mismatch_samples = _query_dicts(
        connection,
        """
        SELECT *
          FROM native_shadow_mismatches
         WHERE mismatch_reason IS NOT NULL
         ORDER BY mismatch_reason,structure_id
         LIMIT 1000
        """,
    )
    lineage_samples = _query_dicts(
        connection,
        """
        SELECT *
          FROM native_shadow_lineage_mismatches
         WHERE mismatch_reason IS NOT NULL
         ORDER BY mismatch_reason,structure_id,leg_index
         LIMIT 1000
        """,
    )
    state_rows = _query_dicts(
        connection,
        """
        SELECT data_state,COUNT(*)::BIGINT AS structure_count
          FROM core_native_outcomes_enriched
         GROUP BY 1
         ORDER BY 1
        """,
    )
    provenance_rows = _query_dicts(
        connection,
        """
        SELECT exact_date_provenance_mode,
               data_state,
               COUNT(*)::BIGINT AS structure_count,
               SUM(
                   CASE WHEN data_state='complete'
                              AND net_pnl_per_contract_dollars>0
                        THEN 1 ELSE 0 END
               )*1.0/
               NULLIF(
                   SUM(CASE WHEN data_state='complete'
                            THEN 1 ELSE 0 END),
                   0
               ) AS positive_outcome_fraction,
               AVG(
                   CASE WHEN data_state='complete'
                        THEN net_executable_adjusted_return END
               ) AS average_adjusted_return
          FROM core_native_outcomes_enriched
         GROUP BY 1,2
         ORDER BY 1,structure_count DESC,2
        """,
    )

    paths = {
        "outcome_mismatch_counts":
            output_dir
            / "signalforge_multi_expiration_native_outcome_mismatch_counts.csv",
        "outcome_mismatch_samples":
            output_dir
            / "signalforge_multi_expiration_native_outcome_mismatch_samples.csv",
        "lineage_mismatch_counts":
            output_dir
            / "signalforge_multi_expiration_native_lineage_mismatch_counts.csv",
        "lineage_mismatch_samples":
            output_dir
            / "signalforge_multi_expiration_native_lineage_mismatch_samples.csv",
        "state_counts":
            output_dir
            / "signalforge_multi_expiration_native_state_counts.csv",
        "by_provenance":
            output_dir
            / "signalforge_multi_expiration_native_by_provenance.csv",
    }
    write_csv(paths["outcome_mismatch_counts"], mismatch_rows)
    write_csv(paths["outcome_mismatch_samples"], mismatch_samples)
    write_csv(paths["lineage_mismatch_counts"], lineage_mismatch_rows)
    write_csv(paths["lineage_mismatch_samples"], lineage_samples)
    write_csv(paths["state_counts"], state_rows)
    write_csv(paths["by_provenance"], provenance_rows)

    native_outcomes_path = (
        cache_root
        / "signalforge_multi_expiration_native_exact_date_outcomes.parquet"
    )
    native_lineage_path = (
        cache_root
        / "signalforge_multi_expiration_native_exact_date_lineage.parquet"
    )
    _write_parquet(
        connection,
        """
        SELECT *
          FROM core_native_outcomes_enriched
         ORDER BY structure_id
        """,
        native_outcomes_path,
    )
    _write_parquet(
        connection,
        """
        SELECT *
          FROM core_native_lineage
         ORDER BY structure_id,leg_index
        """,
        native_lineage_path,
    )

    selected_count = int(outcome_counts[0])
    unique_count = int(outcome_counts[1])
    complete_count = int(outcome_counts[2])
    outcome_mismatch_count = int(outcome_counts[3])
    lineage_count = int(outcome_counts[4])
    lineage_mismatch_count = int(outcome_counts[5])
    selected_date_mismatch_count = int(outcome_counts[6])
    expiration_boundary_count = int(outcome_counts[7])
    missing_common_count = int(outcome_counts[8])
    contract_only_count = int(outcome_counts[9])

    state_counts = {
        clean(row["data_state"]): int(row["structure_count"])
        for row in state_rows
    }
    shadow_state_counts = {
        clean(state): int(count)
        for state, count in (
            (inputs["shadow_summary"].get("metrics") or {})
            .get("state_counts", {})
        ).items()
    }

    checks = {
        "selected_rows_exact":
            selected_count == EXPECTED_SELECTED_ROWS,
        "selected_ids_unique":
            unique_count == EXPECTED_SELECTED_ROWS,
        "complete_rows_exact":
            complete_count == EXPECTED_COMPLETE_ROWS,
        "non_complete_rows_exact":
            selected_count - complete_count
            == EXPECTED_NON_COMPLETE_ROWS,
        "state_counts_match_shadow":
            state_counts == shadow_state_counts,
        "outcome_parity_exact":
            outcome_mismatch_count == 0,
        "lineage_rows_exact":
            lineage_count == EXPECTED_CROSS_LAYER_LEG_ROWS,
        "lineage_parity_exact":
            lineage_mismatch_count == 0,
        "selected_dates_exact":
            selected_date_mismatch_count == 0,
        "strict_pre_expiration_boundary":
            expiration_boundary_count == 0,
        "missing_common_date_zero":
            missing_common_count == 0,
        "contract_only_zero":
            contract_only_count == 0,
        "classification_counts_exact":
            dict(native_contract["classification_counts"])
            == {
                "exact_cross_layer_only": EXPECTED_CROSS_LAYER_ROWS,
                "exact_same_layer_common":
                    EXPECTED_SELECTED_ROWS - EXPECTED_CROSS_LAYER_ROWS,
            },
        "synthetic_cross_layer_structures_exact":
            int(
                native_contract["synthetic_counts"][
                    "request_structure_count"
                ]
            )
            == EXPECTED_CROSS_LAYER_ROWS,
        "synthetic_cross_layer_legs_exact":
            int(
                native_contract["synthetic_counts"][
                    "request_structure_leg_count"
                ]
            )
            == EXPECTED_CROSS_LAYER_LEG_ROWS,
        "synthetic_price_conflicts_zero":
            int(
                native_contract["synthetic_counts"][
                    "price_conflict_row_count"
                ]
            )
            == 0,
        "original_control_baseline_rows_exact":
            int(
                control_parity["baseline_stats"].get("row_count") or 0
            )
            == EXPECTED_BASELINE_ROWS,
        "original_control_baseline_overlap_exact":
            control_parity["overlap_count"] == EXPECTED_BASELINE_ROWS,
        "original_control_parity_exact":
            control_parity["mismatch_count"] == 0,
        "shadow_summary_hash_pinned":
            sha256(inputs["shadow_summary_path"])
            == EXPECTED_SHADOW_SUMMARY_SHA256,
        "canonical_mutation_not_performed": True,
        "outcomes_not_merged": True,
        "expectancy_not_rebuilt": True,
        "promotion_not_performed": True,
    }
    blockers = [name for name, passed in checks.items() if not passed]

    summary_path = output_dir / (
        "signalforge_multi_expiration_native_exact_date_"
        "engine_parity_summary.json"
    )
    summary = {
        "adapter_type":
            "multi_expiration_native_exact_date_engine_parity_builder",
        "artifact_type": ARTIFACT_TYPE,
        "schema_version": SCHEMA_VERSION,
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "checks": checks,
        "inputs": {
            "shadow_summary_path": str(inputs["shadow_summary_path"]),
            "shadow_summary_sha256":
                sha256(inputs["shadow_summary_path"]),
            "shadow_outcome_path": str(inputs["shadow_outcome_path"]),
            "shadow_outcome_sha256":
                sha256(inputs["shadow_outcome_path"]),
            "shadow_lineage_path": str(inputs["shadow_lineage_path"]),
            "shadow_lineage_sha256":
                sha256(inputs["shadow_lineage_path"]),
            "parity_source_path":
                str(Path(inspect.getsourcefile(parity) or "")),
            "parity_source_sha256":
                sha256(Path(inspect.getsourcefile(parity) or "")),
            "core_engine_source_path":
                str(Path(inspect.getsourcefile(core_engine) or "")),
            "core_engine_source_sha256":
                sha256(Path(inspect.getsourcefile(core_engine) or "")),
            "quotes_path": str(inputs["quotes_path"]),
            "quotes_sha256": sha256(inputs["quotes_path"]),
        },
        "engine_contract": {
            "contract": core_engine.ENGINE_CONTRACT,
            "coordinated_close_policy_id": preflight.POLICY_ID,
            "economic_policy_id": parity.POLICY_ID,
            "cross_layer_provenance_policy_id":
                shadow.REFERENCE_PROVENANCE_POLICY_ID,
            "selected_date":
                "prespecified_coordinated_close_date_only",
            "strict_pre_expiration_boundary": True,
            "same_layer_rule":
                "existing exact common logical layer",
            "cross_layer_rule":
                "lowest numeric Lxx independently per leg, then layer, "
                "source path, spread and price tie-breakers",
            "original_quote_prices_preserved": True,
            "profitability_used_for_policy_selection": False,
        },
        "metrics": {
            "selected_structure_count": selected_count,
            "selected_unique_structure_id_count": unique_count,
            "complete_outcome_count": complete_count,
            "non_complete_outcome_count":
                selected_count - complete_count,
            "state_counts": state_counts,
            "outcome_mismatch_count": outcome_mismatch_count,
            "outcome_mismatch_reason_counts": {
                clean(row["mismatch_reason"]): int(row["row_count"])
                for row in mismatch_rows
            },
            "lineage_row_count": lineage_count,
            "lineage_mismatch_count": lineage_mismatch_count,
            "lineage_mismatch_reason_counts": {
                clean(row["mismatch_reason"]): int(row["row_count"])
                for row in lineage_mismatch_rows
            },
            "selected_date_mismatch_count":
                selected_date_mismatch_count,
            "at_or_after_first_expiration_count":
                expiration_boundary_count,
            "missing_common_date_count": missing_common_count,
            "multi_expiration_contract_only_count":
                contract_only_count,
            "classification_counts":
                dict(native_contract["classification_counts"]),
            "synthetic_counts":
                dict(native_contract["synthetic_counts"]),
            "original_control_mismatch_count":
                control_parity["mismatch_count"],
            "original_control_mismatch_reason_counts":
                control_parity["mismatch_counts"],
            "original_control_baseline_overlap_count":
                control_parity["overlap_count"],
        },
        "cache": {
            "cache_key": cache_key,
            "cache_root": str(cache_root),
            "native_outcome_path": str(native_outcomes_path),
            "native_outcome_sha256": sha256(native_outcomes_path),
            "native_lineage_path": str(native_lineage_path),
            "native_lineage_sha256": sha256(native_lineage_path),
        },
        "paths": {
            **{name: str(path) for name, path in paths.items()},
            "summary": str(summary_path),
        },
        "assessment": {
            "native_engine_parity_valid": not blockers,
            "multi_expiration_outcome_merge_authorized": not blockers,
            "expectancy_rebuild_authorized": False,
            "interpretation": (
                "The core exact-date coordinated-close engine independently "
                "owns the date, expiration projection and per-leg provenance "
                "contract, while the existing bulk outcome builder continues "
                "to own the audited economic formulas. Zero native-versus-shadow "
                "outcome and lineage mismatches authorize a separate merge stage."
            ),
        },
        "recommended_next_action": (
            "run a shadow merge of the 739,283 native multi-expiration outcomes "
            "into the lifecycle-revised 6,023,199-row universe, validate exact "
            "state replacement and controls, then rebuild label availability "
            "and walk-forward probability/return features. Do not run grouped "
            "selection or expectancy training before those rebuilds pass."
            if not blockers
            else "resolve native-versus-shadow parity blockers before merging outcomes."
        ),
        "canonical_mutation_policy": "none",
        "outcome_merge_performed": False,
        "expectancy_rebuilt": False,
        "training_authorized": False,
        "promotion_performed": False,
        "commit_performed": False,
        "runtime_seconds": time.monotonic() - started,
    }
    write_json(summary_path, summary)

    if not blockers:
        write_json(
            cache_root / "_SUCCESS.json",
            {
                "artifact_type":
                    "signalforge_multi_expiration_native_exact_date_engine_parity_success",
                "schema_version": SCHEMA_VERSION,
                "cache_key": cache_key,
                "completed_utc":
                    datetime.now(timezone.utc).strftime(
                        "%Y%m%dT%H%M%SZ"
                    ),
                "selected_structure_count": selected_count,
                "complete_outcome_count": complete_count,
                "outcome_mismatch_count": outcome_mismatch_count,
                "lineage_mismatch_count": lineage_mismatch_count,
                "native_outcome_path": str(native_outcomes_path),
                "native_outcome_sha256": sha256(native_outcomes_path),
                "native_lineage_path": str(native_lineage_path),
                "native_lineage_sha256": sha256(native_lineage_path),
                "outcome_merge_authorized": True,
                "expectancy_rebuild_authorized": False,
                "canonical_mutation_policy": "none",
                "commit_performed": False,
            },
        )

    connection.close()

    print("", flush=True)
    print(
        "--- multi-expiration native exact-date engine parity compact ---",
        flush=True,
    )
    print(f"is_ready: {summary['is_ready']}", flush=True)
    print(f"blocker_count: {summary['blocker_count']}", flush=True)
    print(f"selected_structure_count: {selected_count:,}", flush=True)
    print(f"complete_outcome_count: {complete_count:,}", flush=True)
    print(f"outcome_mismatch_count: {outcome_mismatch_count:,}", flush=True)
    print(f"lineage_mismatch_count: {lineage_mismatch_count:,}", flush=True)
    print(
        "multi_expiration_outcome_merge_authorized: "
        f"{summary['assessment']['multi_expiration_outcome_merge_authorized']}",
        flush=True,
    )
    print("expectancy_rebuild_authorized: False", flush=True)
    print(
        f"recommended_next_action: {summary['recommended_next_action']}",
        flush=True,
    )
    return summary
