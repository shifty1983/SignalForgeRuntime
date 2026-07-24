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
    multi_expiration_cross_layer_provenance_audit as provenance,
)

SCHEMA_VERSION = (
    "signalforge_multi_expiration_exact_date_cross_layer_economic_preflight.v1_0_1"
)
ARTIFACT_TYPE = (
    "signalforge_multi_expiration_exact_date_cross_layer_economic_preflight"
)

EXPECTED_PREFLIGHT_SOURCE_SHA256 = (
    "bd488a39b27e200b5984a198df76f0710c4b24ae4b2d38e903ac6923442e4911"
)
EXPECTED_PROVENANCE_SOURCE_SHA256 = (
    "6c7f19d46e10e61987e9a5453a32bebb01e063e6efe99496a078dc99a66a7598"
)
EXPECTED_PROVENANCE_SUMMARY_SHA256 = (
    "3d2ea8f8c83e1dc2f324314eb6c0266aaa62140e28ddb411e12fa6d4d45a4467"
)
EXPECTED_PARITY_SOURCE_SHA256 = (
    "c7c17e1f9640f979bdf904b0cbc474f21cc2948c2c8f62631351258522d07dea"
)

EXPECTED_SELECTED_ROWS = 739_283
EXPECTED_EXACT_SAME_LAYER_ROWS = 633_280
EXPECTED_EXACT_CROSS_LAYER_ROWS = 106_003
EXPECTED_CROSS_LAYER_LEG_ROWS = 212_006
EXPECTED_BASELINE_ROWS = 63_094

REFERENCE_PROVENANCE_POLICY_ID = (
    "per_leg_layer_id_priority_exact_date"
)
SYNTHETIC_LAYER_ID = "ZZ_cross_layer_reference"
SYNTHETIC_LAYER_TYPE = "cross_layer_reference"
SYNTHETIC_SOURCE_PATH = (
    "shadow://multi_expiration/"
    "per_leg_layer_id_priority_exact_date"
)

ALLOWED_NON_COMPLETE_STATES = {
    "partial_entry_midpoint_missing",
    "partial_execution_price_kind_flip",
    "partial_executable_risk_capital_missing",
}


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


def _latest_ready_provenance_summary(
    repo_root: Path,
) -> tuple[Path, dict[str, Any]]:
    filename = (
        "signalforge_multi_expiration_cross_layer_"
        "provenance_audit_summary.json"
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
            and clean(policy.get("reference_policy_id"))
            == REFERENCE_PROVENANCE_POLICY_ID
            and int(metrics.get("selected_structure_count") or 0)
            == EXPECTED_SELECTED_ROWS
            and int(metrics.get("exact_same_layer_structure_count") or 0)
            == EXPECTED_EXACT_SAME_LAYER_ROWS
            and int(metrics.get("exact_cross_layer_structure_count") or 0)
            == EXPECTED_EXACT_CROSS_LAYER_ROWS
            and int(metrics.get("reference_usable_structure_count") or 0)
            == EXPECTED_EXACT_CROSS_LAYER_ROWS
            and int(
                metrics.get("reference_invalid_selected_quote_count") or 0
            )
            == 0
            and int(
                metrics.get(
                    "reference_ambiguous_selected_layer_leg_count"
                )
                or 0
            )
            == 0
            and bool(
                assessment.get(
                    "cross_layer_exact_date_economic_preflight_authorized"
                )
            )
        ):
            return path, value
    raise FileNotFoundError(
        f"No ready {filename} satisfied the economic-preflight contract."
    )


def discover_inputs(repo_root: Path) -> dict[str, Any]:
    preflight_source = Path(inspect.getsourcefile(preflight) or "")
    provenance_source = Path(inspect.getsourcefile(provenance) or "")
    parity_source = Path(inspect.getsourcefile(parity) or "")
    expected_sources = {
        preflight_source: EXPECTED_PREFLIGHT_SOURCE_SHA256,
        provenance_source: EXPECTED_PROVENANCE_SOURCE_SHA256,
        parity_source: EXPECTED_PARITY_SOURCE_SHA256,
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

    provenance_summary_path, provenance_summary = (
        _latest_ready_provenance_summary(repo_root)
    )
    actual_summary_hash = sha256(provenance_summary_path)
    if actual_summary_hash != EXPECTED_PROVENANCE_SUMMARY_SHA256:
        raise ValueError(
            "Cross-layer provenance summary changed: "
            f"expected {EXPECTED_PROVENANCE_SUMMARY_SHA256}, "
            f"found {actual_summary_hash}"
        )

    base_inputs = provenance.discover_inputs(repo_root)
    return {
        **base_inputs,
        "preflight_source_path": preflight_source,
        "provenance_source_path": provenance_source,
        "parity_source_path": parity_source,
        "provenance_summary_path": provenance_summary_path,
        "provenance_summary": provenance_summary,
    }


def build_cache_key(inputs: Mapping[str, Any]) -> str:
    payload = {
        "schema_version": SCHEMA_VERSION,
        "preflight_source_sha256":
            sha256(inputs["preflight_source_path"]),
        "provenance_source_sha256":
            sha256(inputs["provenance_source_path"]),
        "parity_source_sha256":
            sha256(inputs["parity_source_path"]),
        "provenance_summary_sha256":
            sha256(inputs["provenance_summary_path"]),
        "quotes_sha256": sha256(inputs["quotes_path"]),
        "reference_provenance_policy_id":
            REFERENCE_PROVENANCE_POLICY_ID,
        "synthetic_layer_id": SYNTHETIC_LAYER_ID,
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode(
            "utf-8"
        )
    ).hexdigest()[:24]


def _resolve_quotes_relation(connection: Any) -> str:
    available = {
        clean(row[0])
        for row in connection.execute(
            """
            SELECT table_name
              FROM information_schema.tables
             WHERE table_name IN ('quotes_valid','quotes_all')
            """
        ).fetchall()
    }
    for candidate in ("quotes_valid", "quotes_all"):
        if candidate in available:
            return candidate
    raise ValueError(
        "No active quote-source relation was found. Expected quotes_valid "
        "from the installed parity source, or the legacy alias quotes_all."
    )


def _validate_quotes_schema(connection: Any) -> str:
    relation = _resolve_quotes_relation(connection)
    columns = preflight._relation_columns(connection, relation)
    required = {
        "option_symbol_norm",
        "quote_date",
        "layer_id",
        "layer_type",
        "source_path",
        "bid",
        "ask",
        "mid",
    }
    missing = sorted(required - columns)
    if missing:
        raise ValueError(
            "Quote warehouse cannot support synthetic exact-date provenance; "
            f"relation={relation}, missing columns: {missing}"
        )
    return relation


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


def _build_provenance_scope(
    connection: Any,
) -> tuple[str, dict[str, int]]:
    projection_mode, state_counts = provenance._build_scope(connection)
    provenance._create_cross_layer_quotes(connection)
    provenance._create_policy_selections(connection)
    return projection_mode, {
        clean(state): int(count)
        for state, count in state_counts.items()
    }


def _create_reference_quote_requests(connection: Any) -> None:
    connection.execute(
        f"""
        CREATE TEMP TABLE reference_quote_requests AS
        SELECT q.structure_id,
               q.leg_index,
               upper(
                   replace(COALESCE(l.option_symbol,''),' ','')
               ) AS option_symbol_norm,
               q.prespecified_coordinated_close_date AS quote_date,
               q.layer_id AS original_layer_id,
               q.layer_type AS original_layer_type,
               q.source_path AS original_source_path,
               q.exit_bid,
               q.exit_ask,
               q.exit_mid,
               q.numeric_layer_rank
          FROM selected_policy_quotes q
          JOIN policy_legs l USING (structure_id,leg_index)
         WHERE q.policy_id=
               {sql_literal(REFERENCE_PROVENANCE_POLICY_ID)}
        """
    )

    connection.execute(
        """
        CREATE TEMP TABLE reference_quote_identity_ranked AS
        SELECT *,
               COUNT(*) OVER (
                   PARTITION BY option_symbol_norm,quote_date
               )::INTEGER AS request_row_count,
               COUNT(
                   DISTINCT
                   COALESCE(CAST(exit_bid AS VARCHAR),'NULL')
                   ||'|'||
                   COALESCE(CAST(exit_ask AS VARCHAR),'NULL')
                   ||'|'||
                   COALESCE(CAST(exit_mid AS VARCHAR),'NULL')
               ) OVER (
                   PARTITION BY option_symbol_norm,quote_date
               )::INTEGER AS distinct_price_tuple_count,
               ROW_NUMBER() OVER (
                   PARTITION BY option_symbol_norm,quote_date
                   ORDER BY
                     COALESCE(numeric_layer_rank,999),
                     original_layer_id,
                     original_source_path,
                     exit_bid,
                     exit_ask,
                     exit_mid
               ) AS identity_row_number
          FROM reference_quote_requests
        """
    )

    connection.execute(
        """
        CREATE TEMP TABLE reference_quote_identity AS
        SELECT option_symbol_norm,
               quote_date,
               original_layer_id,
               original_layer_type,
               original_source_path,
               exit_bid,
               exit_ask,
               exit_mid,
               request_row_count,
               distinct_price_tuple_count
          FROM reference_quote_identity_ranked
         WHERE identity_row_number=1
        """
    )


def _create_synthetic_quote_source(connection: Any) -> dict[str, Any]:
    quote_relation = _validate_quotes_schema(connection)

    request_counts = connection.execute(
        """
        SELECT COUNT(*)::BIGINT,
               COUNT(DISTINCT structure_id)::BIGINT,
               COUNT(DISTINCT structure_id||':'||CAST(leg_index AS VARCHAR))
                   ::BIGINT,
               COUNT(DISTINCT option_symbol_norm||':'||
                      CAST(quote_date AS VARCHAR))::BIGINT,
               SUM(
                   CASE WHEN distinct_price_tuple_count<>1
                        THEN 1 ELSE 0 END
               )::BIGINT
          FROM reference_quote_identity_ranked
        """
    ).fetchone()

    connection.execute(
        f"""
        CREATE TEMP TABLE original_quotes_materialized AS
        SELECT * FROM {quote_identifier(quote_relation)}
        """
    )

    connection.execute(
        f"""
        CREATE TEMP TABLE synthetic_reference_quotes AS
        SELECT * EXCLUDE(match_row_number)
          FROM (
                SELECT q.* REPLACE(
                           {sql_literal(SYNTHETIC_LAYER_ID)}
                               AS layer_id,
                           {sql_literal(SYNTHETIC_LAYER_TYPE)}
                               AS layer_type,
                           {sql_literal(SYNTHETIC_SOURCE_PATH)}
                               AS source_path
                       ),
                       ROW_NUMBER() OVER (
                           PARTITION BY
                             q.option_symbol_norm,
                             q.quote_date
                           ORDER BY
                             q.layer_id,
                             q.source_path,
                             q.bid,
                             q.ask,
                             q.mid
                       ) AS match_row_number
                  FROM original_quotes_materialized q
                  JOIN reference_quote_identity r
                    ON q.option_symbol_norm=r.option_symbol_norm
                   AND q.quote_date=r.quote_date
                   AND q.layer_id=r.original_layer_id
                   AND q.source_path=r.original_source_path
                   AND ABS(q.bid-r.exit_bid)<=1e-9
                   AND ABS(q.ask-r.exit_ask)<=1e-9
                   AND ABS(q.mid-r.exit_mid)<=1e-9
               )
         WHERE match_row_number=1
        """
    )

    synthetic_count = int(
        connection.execute(
            "SELECT COUNT(*) FROM synthetic_reference_quotes"
        ).fetchone()[0]
    )
    identity_count = int(
        connection.execute(
            "SELECT COUNT(*) FROM reference_quote_identity"
        ).fetchone()[0]
    )

    preflight._drop_relation_if_exists(
        connection,
        quote_relation,
    )
    connection.execute(
        f"""
        CREATE TEMP VIEW {quote_identifier(quote_relation)} AS
        SELECT * FROM original_quotes_materialized
        UNION ALL
        SELECT * FROM synthetic_reference_quotes
        """
    )

    return {
        "active_quote_relation": quote_relation,
        "request_row_count": int(request_counts[0]),
        "request_structure_count": int(request_counts[1]),
        "request_structure_leg_count": int(request_counts[2]),
        "request_identity_count": int(request_counts[3]),
        "request_price_conflict_row_count": int(request_counts[4] or 0),
        "reference_identity_count": identity_count,
        "synthetic_quote_count": synthetic_count,
    }


def _build_exact_scope(connection: Any) -> None:
    connection.execute("DROP VIEW IF EXISTS structures_all")
    connection.execute("DROP VIEW IF EXISTS legs_all")
    preflight._drop_scope(connection, "policy")
    preflight._replace_source_views(
        connection,
        force_common_leg_expiration=True,
    )
    parity.build_scope_tables(
        connection,
        prefix="exact",
        structure_filter_sql="TRUE",
    )


def _create_enriched_outcomes(connection: Any) -> None:
    connection.execute(
        f"""
        CREATE TEMP VIEW exact_outcomes_enriched AS
        SELECT e.* REPLACE(
                   {sql_literal(preflight.POLICY_ID)}
                       AS lifecycle_policy_id
               ),
               r.prespecified_coordinated_close_date,
               r.original_earliest_expiration,
               r.original_latest_expiration,
               r.exact_date_layer_state,
               r.residual_class AS prior_residual_class,
               CASE
                 WHEN r.exact_date_layer_state=
                          'exact_cross_layer_only'
                   THEN 'exact_cross_layer_reference'
                 ELSE 'exact_same_layer'
               END AS exact_date_provenance_mode,
               p.selected_layer_pair
                   AS reference_original_layer_pair,
               p.selected_layer_type_pair
                   AS reference_original_layer_type_pair,
               o.lifecycle_policy_id
                   AS source_lifecycle_policy_id,
               {sql_literal(
                   REFERENCE_PROVENANCE_POLICY_ID
               )} AS cross_layer_provenance_policy_id,
               {sql_literal(SYNTHETIC_LAYER_ID)}
                   AS synthetic_cross_layer_id
          FROM exact_planning_outcomes e
          JOIN residual_classification r USING (structure_id)
          JOIN original_structures_all o USING (structure_id)
          LEFT JOIN selected_policy_structures p
            ON e.structure_id=p.structure_id
           AND p.policy_id=
               {sql_literal(REFERENCE_PROVENANCE_POLICY_ID)}
        """
    )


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
        / "multi_expiration_exact_date_cross_layer_economic_preflight_cache"
        / key
    )
    cache_root.mkdir(parents=True, exist_ok=True)

    connection = preflight._open_connection(
        inputs=inputs,
        temp_directory=cache_root / "duckdb_tmp",
        threads=threads,
        memory_limit=memory_limit,
    )

    print("[parity] validating unchanged current-control baseline", flush=True)
    control_parity = _run_control_parity(
        connection,
        inputs["baseline_path"],
    )

    print("[provenance] rebuilding exact-date source selection", flush=True)
    projection_mode, initial_state_counts = _build_provenance_scope(
        connection
    )
    _create_reference_quote_requests(connection)

    print("[quotes] creating bounded synthetic common-layer source", flush=True)
    synthetic_counts = _create_synthetic_quote_source(connection)

    print(
        f"[outcomes] materializing exact-date economics for "
        f"{EXPECTED_SELECTED_ROWS:,} structures",
        flush=True,
    )
    _build_exact_scope(connection)
    _create_enriched_outcomes(connection)

    outcomes_path = (
        cache_root
        / "signalforge_multi_expiration_exact_date_cross_layer_outcomes.parquet"
    )
    lineage_path = (
        cache_root
        / "signalforge_multi_expiration_cross_layer_reference_lineage.parquet"
    )
    _write_parquet(
        connection,
        """
        SELECT *
          FROM exact_outcomes_enriched
         ORDER BY structure_id
        """,
        outcomes_path,
    )
    _write_parquet(
        connection,
        f"""
        SELECT q.structure_id,
               q.leg_index,
               q.option_symbol_norm,
               q.quote_date,
               q.original_layer_id,
               q.original_layer_type,
               q.original_source_path,
               q.exit_bid,
               q.exit_ask,
               q.exit_mid,
               {sql_literal(SYNTHETIC_LAYER_ID)}
                   AS synthetic_layer_id,
               {sql_literal(SYNTHETIC_LAYER_TYPE)}
                   AS synthetic_layer_type,
               {sql_literal(REFERENCE_PROVENANCE_POLICY_ID)}
                   AS provenance_policy_id
          FROM reference_quote_requests q
         ORDER BY structure_id,leg_index
        """,
        lineage_path,
    )

    state_rows = connection.execute(
        """
        SELECT data_state,COUNT(*)::BIGINT
          FROM exact_outcomes_enriched
         GROUP BY 1
         ORDER BY 1
        """
    ).fetchall()
    state_counts = {
        clean(state): int(count)
        for state, count in state_rows
    }
    complete_count = int(state_counts.get("complete", 0))
    non_complete_count = EXPECTED_SELECTED_ROWS - complete_count
    unexpected_states = sorted(
        state
        for state in state_counts
        if state != "complete"
        and state not in ALLOWED_NON_COMPLETE_STATES
    )

    metrics = connection.execute(
        f"""
        SELECT COUNT(*)::BIGINT,
               COUNT(DISTINCT structure_id)::BIGINT,
               SUM(
                   CASE WHEN selected_exit_date<>
                                  prespecified_coordinated_close_date
                        THEN 1 ELSE 0 END
               )::BIGINT,
               SUM(
                   CASE WHEN selected_exit_date IS NULL
                        THEN 1 ELSE 0 END
               )::BIGINT,
               SUM(
                   CASE WHEN selected_exit_date>=
                                  original_earliest_expiration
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
                   CASE WHEN exact_date_provenance_mode=
                                  'exact_cross_layer_reference'
                              AND selected_source_layer_id<>
                                  {sql_literal(SYNTHETIC_LAYER_ID)}
                        THEN 1 ELSE 0 END
               )::BIGINT,
               SUM(
                   CASE WHEN exact_date_provenance_mode=
                                  'exact_same_layer'
                              AND selected_source_layer_id=
                                  {sql_literal(SYNTHETIC_LAYER_ID)}
                        THEN 1 ELSE 0 END
               )::BIGINT,
               SUM(
                   CASE WHEN exact_date_provenance_mode=
                                  'exact_cross_layer_reference'
                        THEN 1 ELSE 0 END
               )::BIGINT,
               SUM(
                   CASE WHEN exact_date_provenance_mode=
                                  'exact_same_layer'
                        THEN 1 ELSE 0 END
               )::BIGINT
          FROM exact_outcomes_enriched
        """
    ).fetchone()

    quote_parity = connection.execute(
        f"""
        SELECT COUNT(*)::BIGINT,
               SUM(
                   CASE WHEN e.structure_id IS NULL
                        THEN 1 ELSE 0 END
               )::BIGINT,
               SUM(
                   CASE WHEN e.selected_exit_date<>q.quote_date
                        THEN 1 ELSE 0 END
               )::BIGINT,
               SUM(
                   CASE WHEN ABS(e.exit_bid-q.exit_bid)>1e-9
                              OR ABS(e.exit_ask-q.exit_ask)>1e-9
                              OR ABS(e.exit_mid-q.exit_mid)>1e-9
                        THEN 1 ELSE 0 END
               )::BIGINT,
               SUM(
                   CASE WHEN e.selected_source_layer_id<>
                                  {sql_literal(SYNTHETIC_LAYER_ID)}
                        THEN 1 ELSE 0 END
               )::BIGINT
          FROM reference_quote_requests q
          LEFT JOIN exact_selected_leg_quotes e
            USING (structure_id,leg_index)
        """
    ).fetchone()

    source_rows = _query_dicts(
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
               ) AS average_adjusted_return,
               MEDIAN(
                   CASE WHEN data_state='complete'
                        THEN net_executable_adjusted_return END
               ) AS median_adjusted_return
          FROM exact_outcomes_enriched
         GROUP BY 1,2
         ORDER BY 1,structure_count DESC,2
        """,
    )
    strategy_rows = _query_dicts(
        connection,
        """
        SELECT strategy,
               holding_period_days,
               exact_date_provenance_mode,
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
          FROM exact_outcomes_enriched
         GROUP BY 1,2,3,4
         ORDER BY structure_count DESC,1,2,3,4
        """,
    )
    year_rows = _query_dicts(
        connection,
        """
        SELECT decision_year,
               exact_date_provenance_mode,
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
               ) AS positive_outcome_fraction
          FROM exact_outcomes_enriched
         GROUP BY 1,2,3
         ORDER BY 1,2,structure_count DESC,3
        """,
    )
    candidate_rows = _query_dicts(
        connection,
        """
        SELECT CASE WHEN is_current_control THEN 'current_control'
                    ELSE 'expanded_alternative' END AS candidate_type,
               exact_date_provenance_mode,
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
               ) AS positive_outcome_fraction
          FROM exact_outcomes_enriched
         GROUP BY 1,2,3
         ORDER BY 1,2,structure_count DESC,3
        """,
    )
    close_source_rows = _query_dicts(
        connection,
        """
        SELECT close_source,
               exact_date_provenance_mode,
               data_state,
               COUNT(*)::BIGINT AS structure_count,
               AVG(
                   CASE WHEN data_state='complete'
                        THEN net_executable_adjusted_return END
               ) AS average_adjusted_return,
               MEDIAN(
                   CASE WHEN data_state='complete'
                        THEN net_executable_adjusted_return END
               ) AS median_adjusted_return
          FROM exact_outcomes_enriched
         JOIN selected_policy_rows USING (structure_id)
         GROUP BY 1,2,3
         ORDER BY 1,2,structure_count DESC,3
        """,
    )
    layer_rows = _query_dicts(
        connection,
        """
        SELECT selected_source_layer_id,
               exact_date_provenance_mode,
               data_state,
               COUNT(*)::BIGINT AS structure_count
          FROM exact_outcomes_enriched
         GROUP BY 1,2,3
         ORDER BY structure_count DESC,1,2,3
        """,
    )
    state_report = [
        {
            "data_state": state,
            "structure_count": count,
            "fraction_of_selected": count / EXPECTED_SELECTED_ROWS,
            "allowed_non_complete_state":
                state == "complete"
                or state in ALLOWED_NON_COMPLETE_STATES,
        }
        for state, count in state_counts.items()
    ]

    paths = {
        "state_counts":
            output_dir
            / "signalforge_multi_expiration_exact_date_state_counts.csv",
        "by_provenance":
            output_dir
            / "signalforge_multi_expiration_exact_date_by_provenance.csv",
        "by_strategy_horizon":
            output_dir
            / "signalforge_multi_expiration_exact_date_by_strategy_horizon.csv",
        "by_year":
            output_dir
            / "signalforge_multi_expiration_exact_date_by_year.csv",
        "candidate_type":
            output_dir
            / "signalforge_multi_expiration_exact_date_candidate_type.csv",
        "by_close_source":
            output_dir
            / "signalforge_multi_expiration_exact_date_by_close_source.csv",
        "selected_layers":
            output_dir
            / "signalforge_multi_expiration_exact_date_selected_layers.csv",
    }
    write_csv(paths["state_counts"], state_report)
    write_csv(paths["by_provenance"], source_rows)
    write_csv(paths["by_strategy_horizon"], strategy_rows)
    write_csv(paths["by_year"], year_rows)
    write_csv(paths["candidate_type"], candidate_rows)
    write_csv(paths["by_close_source"], close_source_rows)
    write_csv(paths["selected_layers"], layer_rows)

    total_rows = int(metrics[0])
    unique_ids = int(metrics[1])
    selected_date_mismatch_count = int(metrics[2] or 0)
    missing_selected_exit_count = int(metrics[3] or 0)
    at_or_after_expiration_count = int(metrics[4] or 0)
    contract_only_count = int(metrics[5] or 0)
    missing_common_date_count = int(metrics[6] or 0)
    invalid_complete_economics_count = int(metrics[7] or 0)
    cross_layer_wrong_layer_count = int(metrics[8] or 0)
    same_layer_synthetic_count = int(metrics[9] or 0)
    cross_layer_count = int(metrics[10] or 0)
    same_layer_count = int(metrics[11] or 0)

    checks = {
        "selected_rows_exact":
            total_rows == EXPECTED_SELECTED_ROWS,
        "selected_ids_unique":
            unique_ids == EXPECTED_SELECTED_ROWS,
        "same_layer_rows_exact":
            same_layer_count == EXPECTED_EXACT_SAME_LAYER_ROWS,
        "cross_layer_rows_exact":
            cross_layer_count == EXPECTED_EXACT_CROSS_LAYER_ROWS,
        "reference_request_structures_exact":
            synthetic_counts["request_structure_count"]
            == EXPECTED_EXACT_CROSS_LAYER_ROWS,
        "reference_request_structure_legs_exact":
            synthetic_counts["request_structure_leg_count"]
            == EXPECTED_CROSS_LAYER_LEG_ROWS,
        "reference_request_price_conflicts_zero":
            synthetic_counts["request_price_conflict_row_count"] == 0,
        "synthetic_identity_coverage_exact":
            synthetic_counts["synthetic_quote_count"]
            == synthetic_counts["reference_identity_count"],
        "selected_dates_exact":
            selected_date_mismatch_count == 0,
        "selected_exits_present":
            missing_selected_exit_count == 0,
        "strictly_before_first_expiration":
            at_or_after_expiration_count == 0,
        "contract_only_zero":
            contract_only_count == 0,
        "missing_common_date_zero":
            missing_common_date_count == 0,
        "complete_economics_valid":
            invalid_complete_economics_count == 0,
        "cross_layer_selected_synthetic_exact":
            cross_layer_wrong_layer_count == 0,
        "same_layer_did_not_use_synthetic":
            same_layer_synthetic_count == 0,
        "cross_layer_selected_leg_rows_exact":
            int(quote_parity[0]) == EXPECTED_CROSS_LAYER_LEG_ROWS,
        "cross_layer_selected_leg_rows_present":
            int(quote_parity[1] or 0) == 0,
        "cross_layer_selected_leg_dates_exact":
            int(quote_parity[2] or 0) == 0,
        "cross_layer_selected_leg_prices_exact":
            int(quote_parity[3] or 0) == 0,
        "cross_layer_selected_leg_layer_exact":
            int(quote_parity[4] or 0) == 0,
        "non_complete_states_prespecified":
            not unexpected_states,
        "original_control_baseline_rows_exact":
            int(
                control_parity["baseline_stats"].get("row_count") or 0
            )
            == EXPECTED_BASELINE_ROWS,
        "original_control_baseline_overlap_exact":
            control_parity["overlap_count"] == EXPECTED_BASELINE_ROWS,
        "original_control_parity_exact":
            control_parity["mismatch_count"] == 0,
        "provenance_summary_hash_pinned":
            sha256(inputs["provenance_summary_path"])
            == EXPECTED_PROVENANCE_SUMMARY_SHA256,
        "canonical_mutation_not_performed": True,
        "outcomes_not_merged": True,
        "expectancy_not_rebuilt": True,
        "promotion_not_performed": True,
    }
    blockers = [name for name, passed in checks.items() if not passed]

    warnings: list[str] = []
    if non_complete_count:
        warnings.append(
            f"{non_complete_count:,} exact-date structures remain in "
            "prespecified entry-price, execution-price-kind, or risk-capital "
            "data-quality states."
        )
    if (
        synthetic_counts["request_row_count"]
        > synthetic_counts["request_identity_count"]
    ):
        warnings.append(
            "Some cross-layer leg requests share a contract and date; the "
            "synthetic source deduplicates them at the quote-identity level."
        )

    summary_path = output_dir / (
        "signalforge_multi_expiration_exact_date_cross_layer_"
        "economic_preflight_summary.json"
    )
    summary = {
        "adapter_type":
            "multi_expiration_exact_date_cross_layer_economic_preflight_builder",
        "artifact_type": ARTIFACT_TYPE,
        "schema_version": SCHEMA_VERSION,
        "contract":
            "multi_expiration_exact_date_cross_layer_economic_preflight",
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "warning_count": len(warnings),
        "warnings": warnings,
        "checks": checks,
        "inputs": {
            "preflight_source_path":
                str(inputs["preflight_source_path"]),
            "preflight_source_sha256":
                sha256(inputs["preflight_source_path"]),
            "provenance_source_path":
                str(inputs["provenance_source_path"]),
            "provenance_source_sha256":
                sha256(inputs["provenance_source_path"]),
            "parity_source_path":
                str(inputs["parity_source_path"]),
            "parity_source_sha256":
                sha256(inputs["parity_source_path"]),
            "provenance_summary_path":
                str(inputs["provenance_summary_path"]),
            "provenance_summary_sha256":
                sha256(inputs["provenance_summary_path"]),
            "quotes_path": str(inputs["quotes_path"]),
            "quotes_sha256": sha256(inputs["quotes_path"]),
            "baseline_path": str(inputs["baseline_path"]),
            "baseline_sha256": sha256(inputs["baseline_path"]),
        },
        "policy_contract": {
            "coordinated_close_policy_id": preflight.POLICY_ID,
            "cross_layer_provenance_policy_id":
                REFERENCE_PROVENANCE_POLICY_ID,
            "selected_date":
                "prespecified_coordinated_close_date_only",
            "same_layer_mode":
                "retain existing exact-date common source layer",
            "cross_layer_mode":
                "select one deterministic original layer independently "
                "per leg, then expose the selected rows under one synthetic "
                "logical layer solely to execute existing economic formulas",
            "synthetic_layer_id": SYNTHETIC_LAYER_ID,
            "synthetic_layer_type": SYNTHETIC_LAYER_TYPE,
            "synthetic_source_path": SYNTHETIC_SOURCE_PATH,
            "strictly_before_first_expiration_required": True,
            "selected_quote_prices_must_match_original": True,
            "original_quote_lineage_retained": True,
            "profitability_used_to_select_policy": False,
            "policy_promoted": False,
        },
        "metrics": {
            "selected_structure_count": total_rows,
            "selected_unique_structure_id_count": unique_ids,
            "same_layer_structure_count": same_layer_count,
            "cross_layer_structure_count": cross_layer_count,
            "complete_outcome_count": complete_count,
            "non_complete_outcome_count": non_complete_count,
            "state_counts": state_counts,
            "unexpected_state_names": unexpected_states,
            "selected_date_mismatch_count":
                selected_date_mismatch_count,
            "missing_selected_exit_count":
                missing_selected_exit_count,
            "at_or_after_first_expiration_count":
                at_or_after_expiration_count,
            "multi_expiration_contract_only_count":
                contract_only_count,
            "missing_common_date_count":
                missing_common_date_count,
            "invalid_complete_economics_count":
                invalid_complete_economics_count,
            "cross_layer_wrong_selected_layer_count":
                cross_layer_wrong_layer_count,
            "same_layer_synthetic_selection_count":
                same_layer_synthetic_count,
            "reference_quote_request_counts":
                synthetic_counts,
            "active_quote_relation":
                synthetic_counts["active_quote_relation"],
            "cross_layer_selected_leg_quote_count":
                int(quote_parity[0]),
            "cross_layer_selected_leg_missing_count":
                int(quote_parity[1] or 0),
            "cross_layer_selected_leg_date_mismatch_count":
                int(quote_parity[2] or 0),
            "cross_layer_selected_leg_price_mismatch_count":
                int(quote_parity[3] or 0),
            "original_control_mismatch_count":
                control_parity["mismatch_count"],
            "original_control_mismatch_reason_counts":
                control_parity["mismatch_counts"],
            "original_control_baseline_overlap_count":
                control_parity["overlap_count"],
            "projection_mode": projection_mode,
            "initial_state_counts": initial_state_counts,
        },
        "cache": {
            "cache_key": key,
            "cache_root": str(cache_root),
            "exact_date_outcome_path": str(outcomes_path),
            "exact_date_outcome_sha256": sha256(outcomes_path),
            "cross_layer_lineage_path": str(lineage_path),
            "cross_layer_lineage_sha256": sha256(lineage_path),
        },
        "paths": {
            **{name: str(path) for name, path in paths.items()},
            "summary": str(summary_path),
        },
        "assessment": {
            "exact_date_shadow_outcomes_valid": not blockers,
            "native_exact_date_cross_layer_engine_implementation_authorized":
                not blockers,
            "outcome_merge_authorized": False,
            "expectancy_rebuild_authorized": False,
            "interpretation": (
                "All same-layer and cross-layer structures are evaluated on "
                "the locked coordinated-close date. Cross-layer quote rows are "
                "copied without price changes into a bounded synthetic logical "
                "layer so the installed outcome engine can apply its unchanged "
                "entry, exit, fee, risk-capital and adjusted-return formulas. "
                "Original per-leg source lineage is retained separately."
            ),
        },
        "recommended_next_action": (
            "implement a native exact-date coordinated-close mode in the core "
            "outcome engine with the pinned per-leg provenance hierarchy, rerun "
            "native-versus-shadow outcome parity, and only then merge validated "
            "multi-expiration outcomes. Do not rebuild expectancy yet."
            if not blockers
            else "resolve exact-date cross-layer economic blockers before changing the core outcome engine."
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

    if not blockers:
        write_json(
            cache_root / "_SUCCESS.json",
            {
                "artifact_type":
                    "signalforge_multi_expiration_exact_date_cross_layer_economic_preflight_success",
                "schema_version": SCHEMA_VERSION,
                "cache_key": key,
                "completed_utc":
                    datetime.now(timezone.utc).strftime(
                        "%Y%m%dT%H%M%SZ"
                    ),
                "selected_structure_count": total_rows,
                "complete_outcome_count": complete_count,
                "exact_date_outcome_path": str(outcomes_path),
                "exact_date_outcome_sha256": sha256(outcomes_path),
                "cross_layer_lineage_path": str(lineage_path),
                "cross_layer_lineage_sha256": sha256(lineage_path),
                "canonical_mutation_policy": "none",
                "outcome_merge_performed": False,
                "expectancy_rebuilt": False,
                "promotion_performed": False,
                "commit_performed": False,
            },
        )

    connection.execute("DROP VIEW IF EXISTS structures_all")
    connection.execute("DROP VIEW IF EXISTS legs_all")
    preflight._drop_relation_if_exists(
        connection,
        clean(synthetic_counts["active_quote_relation"]),
    )
    preflight._drop_scope(connection, "exact")
    connection.close()

    print("", flush=True)
    print(
        "--- multi-expiration exact-date cross-layer economic preflight compact ---",
        flush=True,
    )
    print(f"is_ready: {summary['is_ready']}", flush=True)
    print(f"blocker_count: {summary['blocker_count']}", flush=True)
    print(f"selected_structure_count: {total_rows:,}", flush=True)
    print(f"complete_outcome_count: {complete_count:,}", flush=True)
    print(f"non_complete_outcome_count: {non_complete_count:,}", flush=True)
    print(
        f"selected_date_mismatch_count: {selected_date_mismatch_count:,}",
        flush=True,
    )
    print(
        f"missing_common_date_count: {missing_common_date_count:,}",
        flush=True,
    )
    print(
        f"at_or_after_first_expiration_count: "
        f"{at_or_after_expiration_count:,}",
        flush=True,
    )
    print(
        "native_exact_date_cross_layer_engine_implementation_authorized: "
        f"{summary['assessment']['native_exact_date_cross_layer_engine_implementation_authorized']}",
        flush=True,
    )
    print("outcome_merge_authorized: False", flush=True)
    print("expectancy_rebuild_authorized: False", flush=True)
    print(
        f"recommended_next_action: {summary['recommended_next_action']}",
        flush=True,
    )
    return summary
