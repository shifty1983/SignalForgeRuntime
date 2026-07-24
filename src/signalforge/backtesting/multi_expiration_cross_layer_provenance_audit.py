from __future__ import annotations

import csv
import hashlib
import inspect
import json
import os
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from signalforge.backtesting import (
    multi_expiration_coordinated_close_policy_economic_preflight as preflight,
)
from signalforge.backtesting import (
    multi_expiration_coordinated_close_residual_diagnostic as residual,
)

SCHEMA_VERSION = (
    "signalforge_multi_expiration_cross_layer_provenance_audit.v1"
)
ARTIFACT_TYPE = (
    "signalforge_multi_expiration_cross_layer_provenance_audit"
)

EXPECTED_PREFLIGHT_SOURCE_SHA256 = (
    "bd488a39b27e200b5984a198df76f0710c4b24ae4b2d38e903ac6923442e4911"
)
EXPECTED_RESIDUAL_SOURCE_SHA256 = (
    "b16179fb5ad19da7120e05db464c7ffaeddb27a8d0ce33d3aefc29d754bdd44d"
)
EXPECTED_RESIDUAL_SUMMARY_SHA256 = (
    "f44705c11b4d1270b95e22fb1be756523c289bb483a9b0ef1ff03883970587f4"
)

EXPECTED_SELECTED_ROWS = 739_283
EXPECTED_EXACT_SAME_LAYER_ROWS = 633_280
EXPECTED_EXACT_CROSS_LAYER_ROWS = 106_003
EXPECTED_MISSING_SAME_LAYER_ROWS = 95_935
EXPECTED_LATER_SAME_LAYER_ROWS = 10_067
EXPECTED_ON_FIRST_EXPIRATION_ROWS = 1_330

REFERENCE_POLICY_ID = "per_leg_layer_id_priority_exact_date"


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


def _latest_ready_residual_summary(
    repo_root: Path,
) -> tuple[Path, dict[str, Any]]:
    filename = (
        "signalforge_multi_expiration_coordinated_close_"
        "residual_diagnostic_summary.json"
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
        if (
            bool(value.get("is_ready"))
            and int(value.get("blocker_count") or 0) == 0
            and int(metrics.get("selected_structure_count") or 0)
            == EXPECTED_SELECTED_ROWS
            and int(metrics.get("exact_same_layer_common_count") or 0)
            == EXPECTED_EXACT_SAME_LAYER_ROWS
            and int(metrics.get("exact_cross_layer_only_count") or 0)
            == EXPECTED_EXACT_CROSS_LAYER_ROWS
            and int(metrics.get("missing_common_date_count") or 0)
            == EXPECTED_MISSING_SAME_LAYER_ROWS
            and int(metrics.get("selected_exit_date_mismatch_count") or 0)
            == EXPECTED_LATER_SAME_LAYER_ROWS
            and int(
                metrics.get("selected_exit_on_first_expiration_count") or 0
            )
            == EXPECTED_ON_FIRST_EXPIRATION_ROWS
        ):
            return path, value
    raise FileNotFoundError(
        f"No ready {filename} satisfied the provenance-audit contract."
    )


def discover_inputs(repo_root: Path) -> dict[str, Any]:
    preflight_source = Path(inspect.getsourcefile(preflight) or "")
    residual_source = Path(inspect.getsourcefile(residual) or "")
    expected_sources = {
        preflight_source: EXPECTED_PREFLIGHT_SOURCE_SHA256,
        residual_source: EXPECTED_RESIDUAL_SOURCE_SHA256,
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

    residual_summary_path, residual_summary = (
        _latest_ready_residual_summary(repo_root)
    )
    actual_residual_hash = sha256(residual_summary_path)
    if actual_residual_hash != EXPECTED_RESIDUAL_SUMMARY_SHA256:
        raise ValueError(
            "Residual diagnostic summary changed: "
            f"expected {EXPECTED_RESIDUAL_SUMMARY_SHA256}, "
            f"found {actual_residual_hash}"
        )

    base_inputs = preflight.discover_inputs(repo_root)
    return {
        **base_inputs,
        "preflight_source_path": preflight_source,
        "residual_source_path": residual_source,
        "residual_summary_path": residual_summary_path,
        "residual_summary": residual_summary,
    }


def build_cache_key(inputs: Mapping[str, Any]) -> str:
    payload = {
        "schema_version": SCHEMA_VERSION,
        "preflight_source_sha256":
            sha256(inputs["preflight_source_path"]),
        "residual_source_sha256":
            sha256(inputs["residual_source_path"]),
        "residual_summary_sha256":
            sha256(inputs["residual_summary_path"]),
        "quotes_sha256": sha256(inputs["quotes_path"]),
        "reference_policy_id": REFERENCE_POLICY_ID,
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode(
            "utf-8"
        )
    ).hexdigest()[:24]


def _build_scope(connection: Any) -> tuple[str, dict[str, int]]:
    projection_mode, state_counts = residual.build_diagnostic_scope(connection)
    residual.create_exact_date_coverage(connection)
    residual.create_residual_classification(connection)
    return projection_mode, state_counts


def _create_cross_layer_quotes(connection: Any) -> None:
    connection.execute(
        """
        CREATE TEMP TABLE cross_layer_structures AS
        SELECT r.*,
               s.selected_leg_count
          FROM residual_classification r
          JOIN selected_policy_rows s USING (structure_id)
         WHERE r.exact_date_layer_state='exact_cross_layer_only'
        """
    )

    connection.execute(
        """
        CREATE TEMP TABLE cross_layer_quote_rows AS
        SELECT r.structure_id,
               r.source_strategy_candidate_id,
               r.symbol,
               r.decision_date,
               r.decision_year,
               r.strategy,
               r.holding_period_days,
               r.is_current_control,
               r.close_source,
               r.prespecified_coordinated_close_date,
               r.original_earliest_expiration,
               r.original_latest_expiration,
               r.residual_class,
               r.selected_leg_count,
               q.leg_index,
               q.layer_id,
               q.layer_type,
               q.source_path,
               q.exit_bid,
               q.exit_ask,
               q.exit_mid,
               TRY_CAST(
                   regexp_extract(q.layer_id,'L([0-9]+)',1)
                   AS INTEGER
               ) AS numeric_layer_rank,
               CASE
                 WHEN q.exit_bid IS NULL
                   OR q.exit_ask IS NULL
                   OR q.exit_mid IS NULL
                   OR NOT isfinite(q.exit_bid)
                   OR NOT isfinite(q.exit_ask)
                   OR NOT isfinite(q.exit_mid)
                   OR q.exit_bid<0
                   OR q.exit_ask<q.exit_bid
                   OR q.exit_mid<q.exit_bid-1e-9
                   OR q.exit_mid>q.exit_ask+1e-9
                 THEN 1 ELSE 0
               END::INTEGER AS invalid_quote_flag,
               CASE
                 WHEN q.exit_mid IS NULL
                   OR ABS(q.exit_mid)<=1e-12
                 THEN NULL
                 ELSE (q.exit_ask-q.exit_bid)/ABS(q.exit_mid)
               END AS relative_spread
          FROM cross_layer_structures r
          JOIN policy_leg_quotes q USING (structure_id)
         WHERE q.quote_date=r.prespecified_coordinated_close_date
        """
    )

    connection.execute(
        """
        CREATE TEMP TABLE layer_leg_groups AS
        SELECT structure_id,
               leg_index,
               layer_id,
               ANY_VALUE(layer_type) AS layer_type,
               COUNT(*)::INTEGER AS physical_row_count,
               COUNT(DISTINCT source_path)::INTEGER
                   AS physical_source_count,
               MIN(exit_bid) AS minimum_exit_bid,
               MAX(exit_bid) AS maximum_exit_bid,
               MIN(exit_ask) AS minimum_exit_ask,
               MAX(exit_ask) AS maximum_exit_ask,
               MIN(exit_mid) AS minimum_exit_mid,
               MAX(exit_mid) AS maximum_exit_mid,
               MAX(invalid_quote_flag)::INTEGER
                   AS any_invalid_quote_flag,
               MAX(relative_spread) AS maximum_relative_spread,
               MIN(numeric_layer_rank) AS numeric_layer_rank,
               MAX(maximum_exit_bid-minimum_exit_bid)
                   OVER (PARTITION BY structure_id,leg_index)
                   AS leg_bid_range,
               MAX(maximum_exit_ask-minimum_exit_ask)
                   OVER (PARTITION BY structure_id,leg_index)
                   AS leg_ask_range,
               MAX(maximum_exit_mid-minimum_exit_mid)
                   OVER (PARTITION BY structure_id,leg_index)
                   AS leg_mid_range
          FROM cross_layer_quote_rows
         GROUP BY 1,2,3
        """
    )

    connection.execute(
        """
        CREATE TEMP TABLE deduplicated_layer_leg_quotes AS
        SELECT *
          FROM (
                SELECT q.*,
                       COUNT(*) OVER (
                           PARTITION BY structure_id,leg_index,layer_id
                       )::INTEGER AS physical_row_count,
                       MAX(exit_bid) OVER (
                           PARTITION BY structure_id,leg_index,layer_id
                       )
                       -MIN(exit_bid) OVER (
                           PARTITION BY structure_id,leg_index,layer_id
                       ) AS same_layer_bid_range,
                       MAX(exit_ask) OVER (
                           PARTITION BY structure_id,leg_index,layer_id
                       )
                       -MIN(exit_ask) OVER (
                           PARTITION BY structure_id,leg_index,layer_id
                       ) AS same_layer_ask_range,
                       MAX(exit_mid) OVER (
                           PARTITION BY structure_id,leg_index,layer_id
                       )
                       -MIN(exit_mid) OVER (
                           PARTITION BY structure_id,leg_index,layer_id
                       ) AS same_layer_mid_range,
                       ROW_NUMBER() OVER (
                           PARTITION BY structure_id,leg_index,layer_id
                           ORDER BY source_path,exit_bid,exit_ask,exit_mid
                       ) AS same_layer_row_number
                  FROM cross_layer_quote_rows q
               )
         WHERE same_layer_row_number=1
        """
    )


def _create_policy_selections(connection: Any) -> None:
    connection.execute(
        """
        CREATE TEMP TABLE policy_quote_candidates AS
        SELECT 'per_leg_layer_id_priority_exact_date' AS policy_id,
               q.*,
               ROW_NUMBER() OVER (
                   PARTITION BY structure_id,leg_index
                   ORDER BY
                     COALESCE(numeric_layer_rank,999),
                     layer_id,
                     source_path,
                     relative_spread,
                     exit_bid,
                     exit_ask
               ) AS policy_row_number
          FROM deduplicated_layer_leg_quotes q

        UNION ALL

        SELECT 'per_leg_execution_raw_canonical_exact_date' AS policy_id,
               q.*,
               ROW_NUMBER() OVER (
                   PARTITION BY structure_id,leg_index
                   ORDER BY
                     CASE lower(COALESCE(layer_type,''))
                       WHEN 'execution_feature' THEN 0
                       WHEN 'raw_or_source_raw' THEN 1
                       WHEN 'canonical_or_normalized' THEN 2
                       ELSE 3
                     END,
                     COALESCE(numeric_layer_rank,999),
                     layer_id,
                     source_path
               ) AS policy_row_number
          FROM deduplicated_layer_leg_quotes q

        UNION ALL

        SELECT 'per_leg_canonical_execution_raw_exact_date' AS policy_id,
               q.*,
               ROW_NUMBER() OVER (
                   PARTITION BY structure_id,leg_index
                   ORDER BY
                     CASE lower(COALESCE(layer_type,''))
                       WHEN 'canonical_or_normalized' THEN 0
                       WHEN 'execution_feature' THEN 1
                       WHEN 'raw_or_source_raw' THEN 2
                       ELSE 3
                     END,
                     COALESCE(numeric_layer_rank,999),
                     layer_id,
                     source_path
               ) AS policy_row_number
          FROM deduplicated_layer_leg_quotes q

        UNION ALL

        SELECT 'per_leg_tightest_spread_exact_date' AS policy_id,
               q.*,
               ROW_NUMBER() OVER (
                   PARTITION BY structure_id,leg_index
                   ORDER BY
                     COALESCE(relative_spread,1e100),
                     COALESCE(numeric_layer_rank,999),
                     layer_id,
                     source_path
               ) AS policy_row_number
          FROM deduplicated_layer_leg_quotes q
        """
    )

    connection.execute(
        """
        CREATE TEMP TABLE selected_policy_quotes AS
        SELECT *
          FROM policy_quote_candidates
         WHERE policy_row_number=1
        """
    )

    connection.execute(
        """
        CREATE TEMP TABLE selected_policy_structures AS
        WITH aggregated AS (
            SELECT policy_id,
                   structure_id,
                   COUNT(*)::INTEGER AS selected_quote_row_count,
                   COUNT(DISTINCT leg_index)::INTEGER
                       AS selected_leg_count,
                   SUM(invalid_quote_flag)::INTEGER
                       AS invalid_selected_quote_count,
                   SUM(
                       CASE WHEN physical_row_count>1
                                  AND (
                                    same_layer_bid_range>1e-9
                                    OR same_layer_ask_range>1e-9
                                    OR same_layer_mid_range>1e-9
                                  )
                            THEN 1 ELSE 0 END
                   )::INTEGER AS ambiguous_selected_layer_leg_count,
                   string_agg(
                       CAST(leg_index AS VARCHAR)||':'||layer_id,
                       '|'
                       ORDER BY leg_index
                   ) AS selected_layer_pair,
                   string_agg(
                       CAST(leg_index AS VARCHAR)||':'||layer_type,
                       '|'
                       ORDER BY leg_index
                   ) AS selected_layer_type_pair,
                   SUM(
                       CASE
                         WHEN lower(COALESCE(l.action,''))='buy'
                           THEN l.quantity*q.exit_bid
                         WHEN lower(COALESCE(l.action,''))='sell'
                           THEN -l.quantity*q.exit_ask
                         ELSE NULL
                       END
                   ) AS exit_executable_value_proxy,
                   MAX(relative_spread) AS maximum_selected_relative_spread
              FROM selected_policy_quotes q
              LEFT JOIN policy_legs l USING (structure_id,leg_index)
             GROUP BY 1,2
        )
        SELECT a.*,
               r.selected_leg_count AS required_leg_count,
               r.strategy,
               r.holding_period_days,
               r.decision_year,
               r.is_current_control,
               r.close_source,
               r.residual_class,
               r.prespecified_coordinated_close_date,
               r.original_earliest_expiration,
               CASE
                 WHEN a.selected_leg_count=r.selected_leg_count
                      AND a.selected_quote_row_count=r.selected_leg_count
                      AND a.invalid_selected_quote_count=0
                      AND a.ambiguous_selected_layer_leg_count=0
                   THEN 1 ELSE 0
               END::INTEGER AS policy_usable_flag
          FROM aggregated a
          JOIN cross_layer_structures r USING (structure_id)
        """
    )

    connection.execute(
        """
        CREATE TEMP TABLE policy_sensitivity AS
        SELECT structure_id,
               COUNT(DISTINCT selected_layer_pair)::INTEGER
                   AS distinct_selected_layer_pair_count,
               MAX(exit_executable_value_proxy)
                   -MIN(exit_executable_value_proxy)
                   AS exit_value_proxy_range,
               MAX(maximum_selected_relative_spread)
                   AS maximum_policy_relative_spread
          FROM selected_policy_structures
         GROUP BY 1
        """
    )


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
        / "multi_expiration_cross_layer_provenance_cache"
        / cache_key
    )
    cache_root.mkdir(parents=True, exist_ok=True)

    connection = preflight._open_connection(
        inputs=inputs,
        temp_directory=cache_root / "duckdb_tmp",
        threads=threads,
        memory_limit=memory_limit,
    )

    print("[scope] rebuilding pinned coordinated-close scope", flush=True)
    projection_mode, state_counts = _build_scope(connection)
    print("[quotes] materializing exact-date cross-layer candidates", flush=True)
    _create_cross_layer_quotes(connection)
    print("[policies] evaluating deterministic per-leg provenance rules", flush=True)
    _create_policy_selections(connection)

    overall = connection.execute(
        f"""
        SELECT
          (SELECT COUNT(*) FROM residual_classification)::BIGINT,
          (SELECT COUNT(*) FROM cross_layer_structures)::BIGINT,
          (SELECT COUNT(DISTINCT structure_id)
             FROM cross_layer_structures)::BIGINT,
          (SELECT COUNT(*)
             FROM cross_layer_quote_rows)::BIGINT,
          (SELECT COUNT(*)
             FROM cross_layer_structures
            WHERE prespecified_coordinated_close_date>=
                  original_earliest_expiration)::BIGINT,
          (SELECT COUNT(*)
             FROM layer_leg_groups
            WHERE any_invalid_quote_flag<>0)::BIGINT,
          (SELECT COUNT(*)
             FROM layer_leg_groups
            WHERE physical_row_count>1
              AND (
                maximum_exit_bid-minimum_exit_bid>1e-9
                OR maximum_exit_ask-minimum_exit_ask>1e-9
                OR maximum_exit_mid-minimum_exit_mid>1e-9
              ))::BIGINT,
          (SELECT COUNT(*)
             FROM selected_policy_structures
            WHERE policy_id={sql_literal(REFERENCE_POLICY_ID)}
              AND policy_usable_flag=1)::BIGINT,
          (SELECT COUNT(*)
             FROM selected_policy_structures
            WHERE policy_id={sql_literal(REFERENCE_POLICY_ID)}
              AND invalid_selected_quote_count<>0)::BIGINT,
          (SELECT COUNT(*)
             FROM selected_policy_structures
            WHERE policy_id={sql_literal(REFERENCE_POLICY_ID)}
              AND ambiguous_selected_layer_leg_count<>0)::BIGINT,
          (SELECT COUNT(*)
             FROM policy_sensitivity
            WHERE distinct_selected_layer_pair_count>1)::BIGINT,
          (SELECT COUNT(*)
             FROM policy_sensitivity
            WHERE exit_value_proxy_range>0.01)::BIGINT,
          (SELECT COUNT(*)
             FROM policy_sensitivity
            WHERE exit_value_proxy_range>0.05)::BIGINT
        """
    ).fetchone()

    policy_rows = _query_dicts(
        connection,
        """
        SELECT policy_id,
               COUNT(*)::BIGINT AS structure_count,
               SUM(policy_usable_flag)::BIGINT AS usable_structure_count,
               SUM(invalid_selected_quote_count)::BIGINT
                   AS invalid_selected_quote_count,
               SUM(ambiguous_selected_layer_leg_count)::BIGINT
                   AS ambiguous_selected_layer_leg_count,
               COUNT(DISTINCT selected_layer_pair)::BIGINT
                   AS distinct_layer_pair_count,
               MEDIAN(maximum_selected_relative_spread)
                   AS median_maximum_selected_relative_spread,
               quantile_cont(
                   maximum_selected_relative_spread,
                   0.90
               ) AS p90_maximum_selected_relative_spread,
               AVG(exit_executable_value_proxy)
                   AS average_exit_executable_value_proxy
          FROM selected_policy_structures
         GROUP BY 1
         ORDER BY 1
        """,
    )
    pair_rows = _query_dicts(
        connection,
        f"""
        SELECT selected_layer_pair,
               selected_layer_type_pair,
               COUNT(*)::BIGINT AS structure_count,
               SUM(policy_usable_flag)::BIGINT AS usable_structure_count,
               MEDIAN(maximum_selected_relative_spread)
                   AS median_maximum_selected_relative_spread
          FROM selected_policy_structures
         WHERE policy_id={sql_literal(REFERENCE_POLICY_ID)}
         GROUP BY 1,2
         ORDER BY structure_count DESC,1,2
        """,
    )
    layer_rows = _query_dicts(
        connection,
        """
        SELECT leg_index,
               layer_id,
               layer_type,
               COUNT(DISTINCT structure_id)::BIGINT AS structure_count,
               COUNT(*)::BIGINT AS selected_quote_count,
               SUM(invalid_quote_flag)::BIGINT AS invalid_quote_count,
               MEDIAN(relative_spread) AS median_relative_spread,
               quantile_cont(relative_spread,0.90)
                   AS p90_relative_spread
          FROM selected_policy_quotes
         WHERE policy_id='per_leg_layer_id_priority_exact_date'
         GROUP BY 1,2,3
         ORDER BY structure_count DESC,1,2,3
        """,
    )
    availability_rows = _query_dicts(
        connection,
        """
        WITH per_leg AS (
            SELECT structure_id,leg_index,
                   COUNT(DISTINCT layer_id)::INTEGER
                       AS available_layer_count,
                   COUNT(DISTINCT layer_type)::INTEGER
                       AS available_layer_type_count,
                   MAX(exit_bid)-MIN(exit_bid) AS bid_range,
                   MAX(exit_ask)-MIN(exit_ask) AS ask_range,
                   MAX(exit_mid)-MIN(exit_mid) AS mid_range
              FROM deduplicated_layer_leg_quotes
             GROUP BY 1,2
        )
        SELECT available_layer_count,
               available_layer_type_count,
               COUNT(*)::BIGINT AS leg_count,
               SUM(CASE WHEN bid_range>0.01
                              OR ask_range>0.01
                              OR mid_range>0.01
                        THEN 1 ELSE 0 END)::BIGINT
                   AS price_range_over_001_count,
               SUM(CASE WHEN bid_range>0.05
                              OR ask_range>0.05
                              OR mid_range>0.05
                        THEN 1 ELSE 0 END)::BIGINT
                   AS price_range_over_005_count,
               MEDIAN(mid_range) AS median_mid_range,
               quantile_cont(mid_range,0.90) AS p90_mid_range,
               MAX(mid_range) AS maximum_mid_range
          FROM per_leg
         GROUP BY 1,2
         ORDER BY 1,2
        """,
    )
    residual_rows = _query_dicts(
        connection,
        f"""
        SELECT residual_class,
               close_source,
               strategy,
               holding_period_days,
               COUNT(*)::BIGINT AS structure_count,
               SUM(policy_usable_flag)::BIGINT AS usable_structure_count
          FROM selected_policy_structures
         WHERE policy_id={sql_literal(REFERENCE_POLICY_ID)}
         GROUP BY 1,2,3,4
         ORDER BY structure_count DESC,1,2,3,4
        """,
    )
    year_rows = _query_dicts(
        connection,
        f"""
        SELECT decision_year,
               COUNT(*)::BIGINT AS structure_count,
               SUM(policy_usable_flag)::BIGINT AS usable_structure_count
          FROM selected_policy_structures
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
               COUNT(*)::BIGINT AS structure_count,
               SUM(policy_usable_flag)::BIGINT AS usable_structure_count
          FROM selected_policy_structures
         WHERE policy_id={sql_literal(REFERENCE_POLICY_ID)}
         GROUP BY 1
         ORDER BY 1
        """,
    )
    sensitivity_rows = _query_dicts(
        connection,
        """
        SELECT distinct_selected_layer_pair_count,
               CASE
                 WHEN exit_value_proxy_range<=0.01 THEN 'le_0.01'
                 WHEN exit_value_proxy_range<=0.05 THEN 'gt_0.01_le_0.05'
                 WHEN exit_value_proxy_range<=0.25 THEN 'gt_0.05_le_0.25'
                 ELSE 'gt_0.25'
               END AS exit_value_proxy_range_band,
               COUNT(*)::BIGINT AS structure_count,
               MEDIAN(exit_value_proxy_range)
                   AS median_exit_value_proxy_range,
               MAX(exit_value_proxy_range)
                   AS maximum_exit_value_proxy_range
          FROM policy_sensitivity
         GROUP BY 1,2
         ORDER BY 1,2
        """,
    )
    sample_rows = _query_dicts(
        connection,
        f"""
        SELECT p.structure_id,
               p.strategy,
               p.holding_period_days,
               p.decision_year,
               p.close_source,
               p.residual_class,
               p.selected_layer_pair,
               p.selected_layer_type_pair,
               p.exit_executable_value_proxy,
               p.maximum_selected_relative_spread,
               s.distinct_selected_layer_pair_count,
               s.exit_value_proxy_range
          FROM selected_policy_structures p
          JOIN policy_sensitivity s USING (structure_id)
         WHERE p.policy_id={sql_literal(REFERENCE_POLICY_ID)}
         ORDER BY s.exit_value_proxy_range DESC,
                  p.structure_id
         LIMIT 1000
        """,
    )

    paths = {
        "policy_grid":
            output_dir
            / "signalforge_multi_expiration_cross_layer_policy_grid.csv",
        "layer_pairs":
            output_dir
            / "signalforge_multi_expiration_cross_layer_reference_pairs.csv",
        "selected_layers":
            output_dir
            / "signalforge_multi_expiration_cross_layer_selected_layers.csv",
        "availability":
            output_dir
            / "signalforge_multi_expiration_cross_layer_leg_availability.csv",
        "residual_breakdown":
            output_dir
            / "signalforge_multi_expiration_cross_layer_residual_breakdown.csv",
        "year":
            output_dir
            / "signalforge_multi_expiration_cross_layer_by_year.csv",
        "candidate_type":
            output_dir
            / "signalforge_multi_expiration_cross_layer_candidate_type.csv",
        "policy_sensitivity":
            output_dir
            / "signalforge_multi_expiration_cross_layer_policy_sensitivity.csv",
        "samples":
            output_dir
            / "signalforge_multi_expiration_cross_layer_samples.csv",
    }
    write_csv(paths["policy_grid"], policy_rows)
    write_csv(paths["layer_pairs"], pair_rows)
    write_csv(paths["selected_layers"], layer_rows)
    write_csv(paths["availability"], availability_rows)
    write_csv(paths["residual_breakdown"], residual_rows)
    write_csv(paths["year"], year_rows)
    write_csv(paths["candidate_type"], candidate_rows)
    write_csv(paths["policy_sensitivity"], sensitivity_rows)
    write_csv(paths["samples"], sample_rows)

    reference_usable_count = int(overall[7] or 0)
    selected_invalid_count = int(overall[8] or 0)
    selected_ambiguous_count = int(overall[9] or 0)
    pair_sensitive_count = int(overall[10] or 0)
    value_sensitive_001_count = int(overall[11] or 0)
    value_sensitive_005_count = int(overall[12] or 0)

    checks = {
        "selected_universe_exact":
            int(overall[0]) == EXPECTED_SELECTED_ROWS,
        "cross_layer_rows_exact":
            int(overall[1]) == EXPECTED_EXACT_CROSS_LAYER_ROWS,
        "cross_layer_ids_unique":
            int(overall[2]) == EXPECTED_EXACT_CROSS_LAYER_ROWS,
        "cross_layer_quote_rows_nonzero":
            int(overall[3]) > EXPECTED_EXACT_CROSS_LAYER_ROWS,
        "prespecified_date_strictly_before_first_expiration":
            int(overall[4] or 0) == 0,
        "reference_policy_full_coverage":
            reference_usable_count == EXPECTED_EXACT_CROSS_LAYER_ROWS,
        "reference_policy_selected_quotes_valid":
            selected_invalid_count == 0,
        "reference_policy_selected_layers_unambiguous":
            selected_ambiguous_count == 0,
        "residual_summary_hash_pinned":
            sha256(inputs["residual_summary_path"])
            == EXPECTED_RESIDUAL_SUMMARY_SHA256,
        "canonical_mutation_not_performed": True,
        "economic_outcomes_not_materialized": True,
        "outcome_merge_not_performed": True,
        "expectancy_not_rebuilt": True,
        "promotion_not_performed": True,
    }
    blockers = [name for name, passed in checks.items() if not passed]

    warnings: list[str] = []
    if int(overall[5] or 0):
        warnings.append(
            f"{int(overall[5]):,} available layer-leg groups contain at least "
            "one invalid quote row; selected-reference quotes remain separately "
            "validated."
        )
    if int(overall[6] or 0):
        warnings.append(
            f"{int(overall[6]):,} layer-leg groups contain duplicate physical "
            "rows with price differences."
        )
    if pair_sensitive_count:
        warnings.append(
            f"{pair_sensitive_count:,} structures select different layer pairs "
            "under at least one alternative deterministic hierarchy."
        )
    if value_sensitive_001_count:
        warnings.append(
            f"{value_sensitive_001_count:,} structures have more than $0.01 "
            "difference in the exit-value proxy across deterministic policies."
        )

    summary_path = output_dir / (
        "signalforge_multi_expiration_cross_layer_"
        "provenance_audit_summary.json"
    )
    summary = {
        "adapter_type":
            "multi_expiration_cross_layer_provenance_audit_builder",
        "artifact_type": ARTIFACT_TYPE,
        "schema_version": SCHEMA_VERSION,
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
            "residual_source_path":
                str(inputs["residual_source_path"]),
            "residual_source_sha256":
                sha256(inputs["residual_source_path"]),
            "residual_summary_path":
                str(inputs["residual_summary_path"]),
            "residual_summary_sha256":
                sha256(inputs["residual_summary_path"]),
            "quotes_path": str(inputs["quotes_path"]),
            "quotes_sha256": sha256(inputs["quotes_path"]),
            "reference_selected_parquet_glob":
                inputs["selected_glob"],
        },
        "policy_contract": {
            "reference_policy_id": REFERENCE_POLICY_ID,
            "selection_date":
                "prespecified_coordinated_close_date_only",
            "selection_scope":
                "one deterministic source layer independently per leg",
            "reference_layer_order":
                "ascending numeric Lxx layer identifier, then layer_id, "
                "source_path, relative spread and prices",
            "same_layer_requirement_relaxed": True,
            "same_calendar_date_required_for_all_legs": True,
            "strictly_before_first_expiration_required": True,
            "selected_quote_validity_required": True,
            "selected_same_layer_duplicate_price_conflict_allowed": False,
            "profitability_used_to_select_policy": False,
            "policy_promoted": False,
        },
        "metrics": {
            "selected_structure_count": int(overall[0]),
            "exact_same_layer_structure_count":
                EXPECTED_EXACT_SAME_LAYER_ROWS,
            "exact_cross_layer_structure_count": int(overall[1]),
            "cross_layer_quote_row_count": int(overall[3]),
            "reference_usable_structure_count":
                reference_usable_count,
            "reference_invalid_selected_quote_count":
                selected_invalid_count,
            "reference_ambiguous_selected_layer_leg_count":
                selected_ambiguous_count,
            "available_invalid_layer_leg_group_count":
                int(overall[5] or 0),
            "duplicate_conflicting_layer_leg_group_count":
                int(overall[6] or 0),
            "policy_pair_sensitive_structure_count":
                pair_sensitive_count,
            "policy_exit_value_proxy_range_over_001_count":
                value_sensitive_001_count,
            "policy_exit_value_proxy_range_over_005_count":
                value_sensitive_005_count,
            "projection_mode": projection_mode,
            "reconstructed_state_counts": {
                clean(state): int(count)
                for state, count in state_counts.items()
            },
        },
        "assessment": {
            "audit_complete": not blockers,
            "cross_layer_exact_date_economic_preflight_authorized":
                not blockers,
            "native_engine_change_authorized": False,
            "outcome_merge_authorized": False,
            "expectancy_rebuild_authorized": False,
            "interpretation": (
                "The residual diagnostic proved that every unresolved date "
                "case has both legs on the prespecified date but not in one "
                "logical source layer. This stage tests deterministic per-leg "
                "provenance rules without using outcomes. Authorization, when "
                "granted, is limited to a shadow exact-date economic preflight."
            ),
        },
        "paths": {
            **{name: str(path) for name, path in paths.items()},
            "summary": str(summary_path),
        },
        "cache": {
            "cache_key": cache_key,
            "cache_root": str(cache_root),
        },
        "recommended_next_action": (
            "run a shadow exact-date economic preflight using the reference "
            "per-leg layer hierarchy for the 106,003 cross-layer structures, "
            "combine it with the 633,280 exact same-layer structures, and "
            "validate economics and date parity. Do not merge outcomes or "
            "rebuild expectancy until that preflight passes."
            if not blockers
            else "resolve cross-layer provenance blockers before economic evaluation."
        ),
        "canonical_mutation_policy": "none",
        "economic_outcomes_materialized": False,
        "outcome_merge_performed": False,
        "expectancy_rebuilt": False,
        "training_authorized": False,
        "promotion_performed": False,
        "commit_performed": False,
        "runtime_seconds": time.monotonic() - started,
    }
    write_json(summary_path, summary)

    connection.execute("DROP VIEW IF EXISTS structures_all")
    connection.execute("DROP VIEW IF EXISTS legs_all")
    preflight._drop_scope(connection, "policy")
    connection.close()

    print("", flush=True)
    print(
        "--- multi-expiration cross-layer provenance audit compact ---",
        flush=True,
    )
    print(f"is_ready: {summary['is_ready']}", flush=True)
    print(f"blocker_count: {summary['blocker_count']}", flush=True)
    print(
        f"exact_cross_layer_structure_count: {int(overall[1]):,}",
        flush=True,
    )
    print(
        "reference_usable_structure_count: "
        f"{reference_usable_count:,}",
        flush=True,
    )
    print(
        "reference_invalid_selected_quote_count: "
        f"{selected_invalid_count:,}",
        flush=True,
    )
    print(
        "reference_ambiguous_selected_layer_leg_count: "
        f"{selected_ambiguous_count:,}",
        flush=True,
    )
    print(
        "cross_layer_exact_date_economic_preflight_authorized: "
        f"{summary['assessment']['cross_layer_exact_date_economic_preflight_authorized']}",
        flush=True,
    )
    print("outcome_merge_authorized: False", flush=True)
    print("expectancy_rebuild_authorized: False", flush=True)
    print(
        f"recommended_next_action: {summary['recommended_next_action']}",
        flush=True,
    )
    return summary
